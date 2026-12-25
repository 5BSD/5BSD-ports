//go:build freebsd

package bsdharden

import (
	"fmt"
	"os"
	"os/exec"
	"strings"
	"testing"

	"github.com/stretchr/testify/require"
)

const helperEnv = "SPIRE_5BSD_TEST_HARDEN_HELPER"

// As a helper, the test binary runs Init as the daemons do and prints the
// resulting status.
func init() {
	if os.Getenv(helperEnv) != "1" {
		return
	}
	Init("bsdharden-test")
	trace, nnp, err := Status()
	if err != nil {
		fmt.Println("ERROR", err)
		os.Exit(1)
	}
	fmt.Printf("traceDisabled=%v noNewPrivs=%v\n", trace, nnp)
	os.Exit(0)
}

func runHelper(t *testing.T, env ...string) string {
	cmd := exec.Command(os.Args[0], "-test.run=^$")
	cmd.Env = append(append(os.Environ(), helperEnv+"=1"), env...)
	out, err := cmd.CombinedOutput()
	require.NoError(t, err, string(out))
	return strings.TrimSpace(string(out))
}

func TestInitHardens(t *testing.T) {
	require.Equal(t, "traceDisabled=true noNewPrivs=true", runHelper(t))
}

func TestInitEscapeHatch(t *testing.T) {
	require.Equal(t, "traceDisabled=false noNewPrivs=false", runHelper(t, AllowTraceEnv+"=1"))
}

// Only the exact value 1 opens the escape hatch.
func TestInitEscapeHatchExact(t *testing.T) {
	require.Equal(t, "traceDisabled=true noNewPrivs=true", runHelper(t, AllowTraceEnv+"=yes"))
}

// The test process itself is untouched.
func TestStatusOfTestProcess(t *testing.T) {
	trace, nnp, err := Status()
	require.NoError(t, err)
	require.False(t, trace)
	_ = nnp // inherited across exec from whoever ran the test
}
