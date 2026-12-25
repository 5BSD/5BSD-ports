#!/bin/sh
# lang/go126 and lang/go127 in a disposable 5BSD guest, as root: the group calls and starting children under
# other accounts.  $D: pkg-static, go126.pkg, go127.pkg.  No network is needed.
D=${1:-/root/vm-extra.d}; W=$(mktemp -d /tmp/go.XXXXXX); chmod 755 $W; cd $W
npass=0 nfail=0
pass() { npass=$((npass+1)); echo "PASS $*"; }
fail() { nfail=$((nfail+1)); echo "FAIL $*"; }
yes() { n=$1; shift; if "$@" >$W/out 2>&1; then pass "$n"; return 0; fi; fail "$n"; tail -15 $W/out | cut -c1-300 | sed 's/^/    /'; return 1; }
is() { n=$1 want=$2; shift 2; got=$("$@" 2>$W/err); if [ "$got" = "$want" ]; then pass "$n"; else fail "$n: got \"$got\", want \"$want\""; tail -5 $W/err | sed 's/^/    /'; fi; }
export HOME=$W GOCACHE=$W/cache GOPROXY=off GOFLAGS=-mod=mod GOTOOLCHAIN=local CGO_ENABLED=0
mkdir p; cat > p/go.mod <<'M'
module p
go 1.26
M
cat > p/main.go <<'G'
package main

import (
	"fmt"
	"os"
	"os/exec"
	"slices"
	"strconv"
	"syscall"
)

func main() {
	switch os.Args[1] {
	case "groups": // as Go's library reports them
		g, err := os.Getgroups()
		if err != nil {
			fmt.Println(err)
			os.Exit(1)
		}
		slices.Sort(g)
		fmt.Println(slices.Compact(g))
	case "set": // GROUP...: set them, then let id(1) say what the kernel holds
		var g []int
		for _, a := range os.Args[2:] {
			n, _ := strconv.Atoi(a)
			g = append(g, n)
		}
		if err := syscall.Setgroups(g); err != nil {
			fmt.Println(err)
			os.Exit(1)
		}
		run(exec.Command("/usr/bin/id", "-G"))
	case "child": // a child as another account; "keep" leaves the groups alone
		c := exec.Command("/usr/bin/id")
		c.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: 65534, Gid: 65534, Groups: []uint32{5, 69}, NoSetGroups: os.Args[2] == "keep"}}
		run(c)
	case "old": // the old number of getgroups(2), as unpatched Go uses it
		_, _, e := syscall.RawSyscall(79, 0, 0, 0)
		fmt.Println("answered", int(e))
	case "orphan": // a child of another account that outlives us or not
		c := exec.Command("/bin/sleep", os.Args[2])
		c.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: 65534, Gid: 65534}}
		if os.Args[3] == "die" {
			c.SysProcAttr.Pdeathsig = syscall.SIGKILL
		}
		if err := c.Start(); err != nil {
			fmt.Println(err)
			os.Exit(1)
		}
	}
}

func run(c *exec.Cmd) {
	out, err := c.CombinedOutput()
	fmt.Print(string(out))
	if err != nil {
		fmt.Println(err)
		os.Exit(1)
	}
}
G
sysctl kern.osreldate; config=$(sysctl -n kern.conftxt | grep -c '^options.*COMPAT_FREEBSD14'); echo "COMPAT_FREEBSD14 in the kernel: $config"
for v in 126 127; do
	echo "== go$v"
	yes $v-installs $D/pkg-static add $D/go$v.pkg || continue
	go=/usr/local/bin/go$v; $go version
	yes $v-library-test sh -c "$go test -count=1 -v -run 'TestGroupTraps|TestExec|TestZeroSysProcAttr' syscall | tee $W/t; grep -q '^--- PASS: TestGroupTraps' $W/t && ! grep -E '^--- (FAIL|SKIP)|^FAIL' $W/t"
	yes $v-builds sh -c "cd p && $go build -o $W/p$v ." || continue
	P=$W/p$v
	# The kernel's own view comes from id(1), which is not a Go program.  Since FreeBSD 15 getgroups(2) lists
	# only the supplementary groups: the effective group (0, or 65534 in the child) must not be among them.
	is $v-reads-its-groups "[5 69]" sh -c "$P set 5 69 >/dev/null; chroot -u root -g wheel -G 5,69 / $P groups"
	is $v-sets-groups "5 69" $P set 5 69
	is $v-clears-groups "" $P set
	is $v-child-has-the-credential "uid=65534(nobody) gid=65534(nobody) groups=5(operator),69(network)" $P child set
	$P child keep > $W/keep 2>&1; grep -q '^uid=65534' $W/keep && ! grep -q '69(network)' $W/keep && pass $v-child-keeps-groups || { fail $v-child-keeps-groups; cat $W/keep; }
	su -m nobody -c "$P child set" > $W/nb 2>&1; grep -q 'operation not permitted' $W/nb && pass $v-ordinary-user-refused || { fail $v-ordinary-user-refused; cat $W/nb; }
	# Control: the number that Go uses without the patch.  Go's runtime catches the SIGSYS, so the caller sees
	# ENOSYS (78).
	$P old > $W/old 2>&1; r=$?
	if [ $config = 0 ]; then [ $r = 0 ] && grep -qx 'answered 78' $W/old && pass $v-CONTROL-old-number-is-gone || { fail "$v-CONTROL-old-number-is-gone (status $r)"; head -3 $W/old; }
	else echo "NOTE $v: this kernel still answers the old number: $(head -1 $W/old)"; fi
	$P orphan 611$v die; $P orphan 612$v stay; sleep 1
	pgrep -u nobody -f "sleep 611$v" >/dev/null && fail $v-orphan-is-killed || pass $v-orphan-is-killed
	pgrep -u nobody -f "sleep 612$v" >/dev/null && pass $v-CONTROL-orphan-survives || fail $v-CONTROL-orphan-survives
	pkill -f "sleep 612$v"
done
echo "GO_GUEST pass=$npass fail=$nfail"; [ $nfail = 0 ]
