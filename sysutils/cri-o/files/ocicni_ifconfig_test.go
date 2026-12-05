//go:build freebsd

package ocicni

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestIfconfigParsing(t *testing.T) {
	cases := []struct {
		name, text, family, want string
		fail                     bool
	}{
		{"two lines", "epair0b: flags=1 mtu 1500\n\tinet 192.0.2.4/24 broadcast 192.0.2.255\n", "inet", "192.0.2.4/24", false},
		{"multiple lines", "epair0b: flags=1 mtu 1500\n\tinet6 fe80::1%epair0b/64 scopeid 0x1\n\tinet6 2001:db8::4/64\n", "inet6", "2001:db8::4/64", false},
		{"tentative", "epair0b: flags=1 mtu 1500\n\tinet6 2001:db8::1/64 tentative\n\tinet6 2001:db8::2/64\n", "inet6", "2001:db8::2/64", false},
		{"linklocal only", "epair0b: flags=1 mtu 1500\n\tinet6 fe80::1%epair0b/64\n", "inet6", "", true},
		{"wrong interface", "epair1b: flags=1 mtu 1500\n\tinet 192.0.2.4/24\n", "inet", "", true},
		{"multiple interfaces", "epair0b: flags=1\n\tinet 192.0.2.4/24\nepair1b: flags=1\n", "inet", "", true},
		{"malformed", "epair0b: flags=1\n\tinet 192.0.2.4/nope\n", "inet", "", true},
		{"wrong family", "epair0b: flags=1\n\tinet 2001:db8::1/64\n", "inet", "", true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := parseAddress([]byte(tc.text), "epair0b", tc.family)
			if tc.fail {
				if err == nil {
					t.Fatal("expected failure")
				}
				return
			}
			if err != nil || got.String() != tc.want {
				t.Fatalf("got %v %v", got, err)
			}
		})
	}
	for _, label := range []string{"ether", "lladdr"} {
		got, err := parseMAC([]byte("epair0b: flags=1\n\t"+label+" 02:00:00:00:00:01\n"), "epair0b")
		if err != nil || got.String() != "02:00:00:00:00:01" {
			t.Fatalf("MAC %v %v", got, err)
		}
	}
	if _, err := parseMAC([]byte("epair0b: flags=1\n"), "epair0b"); err == nil {
		t.Fatal("missing MAC accepted")
	}
	if _, err := parseMAC([]byte("epair1b: flags=1\n\tlladdr 02:00:00:00:00:01\n"), "epair0b"); err == nil {
		t.Fatal("wrong interface accepted")
	}
}

func TestGetContainerDetailsIfconfig(t *testing.T) {
	dir := t.TempDir()
	script := `#!/bin/sh
[ "$1" = -j ] && [ "$2" = sandbox ] && [ "$3" = -f ] && [ "$5" = epair0b ] || exit 3
case "$6" in
inet) printf 'epair0b: flags=1 mtu 1500\n\tinet 192.0.2.4/24\n';;
inet6) printf 'epair0b: flags=1 mtu 1500\n\tinet6 fe80::1%%epair0b/64\n\tinet6 2001:db8::4/64\n';;
ether) printf 'epair0b: flags=1 mtu 1500\n\tlladdr 02:00:00:00:00:01\n';;
*) exit 4;; esac
`
	if err := os.WriteFile(filepath.Join(dir, "ifconfig"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	ip, mac, err := getContainerDetails(context.Background(), nil, "sandbox", "epair0b", "-4")
	if err != nil || ip.String() != "192.0.2.4/24" || mac.String() != "02:00:00:00:00:01" {
		t.Fatalf("got %v %v %v", ip, mac, err)
	}
	ip, mac, err = getContainerDetails(context.Background(), nil, "sandbox", "epair0b", "-6")
	if err != nil || ip.String() != "2001:db8::4/64" || mac.String() != "02:00:00:00:00:01" {
		t.Fatalf("IPv6 got %v %v %v", ip, mac, err)
	}
}

func TestGetContainerDetailsCanceled(t *testing.T) {
	dir := t.TempDir()
	marker := filepath.Join(dir, "started")
	script := "#!/bin/sh\necho started > " + marker + "\n"
	if err := os.WriteFile(filepath.Join(dir, "ifconfig"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	_, _, err := getContainerDetails(ctx, nil, "sandbox", "epair0b", "-4")
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("got %v, want canceled", err)
	}
	if _, err := os.Stat(marker); !os.IsNotExist(err) {
		t.Fatalf("canceled command started: %v", err)
	}
}

func testGetContainerDetailsCancelAfterStart(t *testing.T, duringMAC bool) {
	t.Helper()
	dir := t.TempDir()
	marker := filepath.Join(dir, "started")
	var script string
	if duringMAC {
		script = "#!/bin/sh\nif [ \"$6\" = inet ]; then printf 'epair0b: flags=1\\n\\tinet 192.0.2.4/24\\n'; else : > \"$MARKER\"; exec /bin/sleep 30; fi\n"
	} else {
		script = "#!/bin/sh\n: > \"$MARKER\"\nexec /bin/sleep 30\n"
	}
	if err := os.WriteFile(filepath.Join(dir, "ifconfig"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	t.Setenv("MARKER", marker)
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	done := make(chan error, 1)
	go func() { _, _, err := getContainerDetails(ctx, nil, "sandbox", "epair0b", "-4"); done <- err }()
	deadline := time.NewTimer(10 * time.Second)
	defer deadline.Stop()
	for {
		if _, err := os.Stat(marker); err == nil {
			break
		} else if !os.IsNotExist(err) {
			t.Fatal(err)
		}
		select {
		case err := <-done:
			t.Fatalf("lookup returned before selected subprocess started: %v", err)
		case <-deadline.C:
			t.Fatal("selected subprocess did not start")
		case <-time.After(10 * time.Millisecond):
		}
	}
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("got %v, want canceled", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("lookup did not return after cancellation")
	}
}
func TestGetContainerDetailsCancelInFlight(t *testing.T) { testGetContainerDetailsCancelAfterStart(t, false) }
func TestGetContainerDetailsCancelDuringMAC(t *testing.T) {
	testGetContainerDetailsCancelAfterStart(t, true)
}
