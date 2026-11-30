// Disposable workload fixture, built for both native FreeBSD and Linux images.
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"runtime"
	"strconv"
	"time"
)

func fail(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
func main() {
	mode := "serve"
	if len(os.Args) > 1 {
		mode = os.Args[1]
	}
	switch mode {
	case "allocate":
		if len(os.Args) != 3 && len(os.Args) != 4 {
			os.Exit(64)
		}
		n, err := strconv.Atoi(os.Args[2])
		fail(err)
		if n < 1 || n > 256*1024*1024 {
			fail(fmt.Errorf("allocation must be between 1 byte and 256 MiB"))
		}
		hold := 0
		if len(os.Args) == 4 {
			hold, err = strconv.Atoi(os.Args[3])
			fail(err)
			if hold < 0 || hold > 30 {
				fail(fmt.Errorf("hold must be between 0 and 30 seconds"))
			}
		}
		memory := make([]byte, n)
		for i := 0; i < len(memory); i += 4096 {
			memory[i] = 1
		}
		memory[len(memory)-1] = 1
		var stats runtime.MemStats
		runtime.ReadMemStats(&stats)
		fail(json.NewEncoder(os.Stdout).Encode(map[string]any{"os": runtime.GOOS, "uid": os.Getuid(), "allocated_bytes": n, "heap_alloc_bytes": stats.HeapAlloc}))
		time.Sleep(time.Duration(hold) * time.Second)
		runtime.KeepAlive(memory)
		if os.Getenv("PROBE_HOLD_MARKER") == "1" {
			fmt.Println("allocation hold complete")
		}
	case "exit":
		if len(os.Args) != 3 {
			os.Exit(64)
		}
		code, err := strconv.Atoi(os.Args[2])
		fail(err)
		fmt.Printf("probe exit %d os=%s\n", code, runtime.GOOS)
		os.Exit(code)
	case "lookup":
		if len(os.Args) != 3 {
			os.Exit(64)
		}
		ips, err := net.LookupHost(os.Args[2])
		fail(err)
		fail(json.NewEncoder(os.Stdout).Encode(ips))
	case "get":
		if len(os.Args) != 3 {
			os.Exit(64)
		}
		client := &http.Client{Timeout: 10 * time.Second}
		res, err := client.Get(os.Args[2])
		fail(err)
		defer res.Body.Close()
		if res.StatusCode != 200 {
			fail(fmt.Errorf("HTTP status %d", res.StatusCode))
		}
		_, err = io.Copy(os.Stdout, res.Body)
		fail(err)
	case "write":
		if len(os.Args) != 4 {
			os.Exit(64)
		}
		fail(os.WriteFile(os.Args[2], []byte(os.Args[3]), 0600))
		fmt.Println("write complete")
	case "read":
		if len(os.Args) != 3 {
			os.Exit(64)
		}
		data, err := os.ReadFile(os.Args[2])
		fail(err)
		fmt.Println(string(data))
	case "serve":
		http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
			host, err := os.Hostname()
			if err != nil {
				http.Error(w, err.Error(), 500)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			json.NewEncoder(w).Encode(map[string]any{"os": runtime.GOOS, "uid": os.Getuid(), "gid": os.Getgid(), "hostname": host, "message": os.Getenv("PROBE_MESSAGE")})
			fmt.Printf("request path=%s peer=%s\n", r.URL.Path, r.RemoteAddr)
		})
		fmt.Printf("probe serving os=%s uid=%d port=8080\n", runtime.GOOS, os.Getuid())
		fail(http.ListenAndServe(":8080", nil))
	default:
		os.Exit(64)
	}
}
