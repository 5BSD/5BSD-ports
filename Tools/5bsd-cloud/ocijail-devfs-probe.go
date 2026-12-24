package main

import (
    "fmt"
    "errors"
    "os"
    "path/filepath"
    "strconv"
    "syscall"
)

func must(ok bool, what string) {
    if !ok { fmt.Fprintln(os.Stderr, "FAIL:", what); os.Exit(1) }
}

func main() {
    must(len(os.Args) == 5, "args: rootmode volumemode uid mutate")
    uid, err := strconv.Atoi(os.Args[3]); must(err == nil, "uid argument")
    must(os.Getuid() == uid, "actual uid")
    for _, name := range []string{"termination-log", "extra-log"} {
        path := "/dev/" + name
        data, err := os.ReadFile(path)
        must(err == nil && string(data) == "original\n", "read source "+name)
        err = os.WriteFile(path, []byte("written-"+name+"\n"), 0666)
        if os.Args[2] == "ro" {
            must(errors.Is(err, syscall.EROFS), "readonly volume denies write")
            data, err = os.ReadFile(path)
            must(err == nil && string(data) == "original\n", "readonly source unchanged")
        } else {
            must(err == nil, "writable volume "+name+": "+fmt.Sprint(err))
        }
    }
    target, err := filepath.EvalSymlinks("/dev/termination-log")
    must(err == nil, "resolve actual backing file")
    err = os.WriteFile(filepath.Join(filepath.Dir(target), "forbidden"), []byte("bad"), 0666)
    must(err != nil, "backing directory denies new file")
    if uid == 0 { must(errors.Is(err, syscall.EROFS), "backing directory is read-only") }
    if os.Args[1] == "ro" {
        err = os.WriteFile("/forbidden-root", []byte("bad"), 0666)
        must(err != nil, "readonly root denies ordinary write")
        if uid == 0 { must(errors.Is(err, syscall.EROFS), "root filesystem is read-only") }
    }
    if os.Args[4] == "mutate" {
        must(os.Remove("/dev/termination-log") == nil, "unlink exposed symlink")
        _, err := os.Lstat("/dev/termination-log")
        must(os.IsNotExist(err), "exposed symlink removed")
    }
    fmt.Println("PASS jailed file mounts")
}
