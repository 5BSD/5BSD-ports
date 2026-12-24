package ocicni

import (
	"context"
	"errors"
	"runtime"
	"testing"
	"time"
)

func TestPodLockCancellationAndReuse(t *testing.T) {
	p := &cniNetworkPlugin{pods: make(map[string]*podLock)}
	pod := &PodNetwork{Name: "test", Namespace: "ns"}
	if err := p.podLock(context.Background(), pod); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- p.podLock(ctx, pod) }()
	deadline := time.Now().Add(30 * time.Second)
	for {
		p.podsLock.Lock()
		refs := p.pods[buildFullPodName(pod)].refcount
		p.podsLock.Unlock()
		if refs == 2 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("waiter did not enter lock queue")
		}
		runtime.Gosched()
	}
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("error = %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("canceled waiter did not return")
	}
	p.podsLock.Lock()
	refs := p.pods[buildFullPodName(pod)].refcount
	p.podsLock.Unlock()
	if refs != 1 {
		t.Fatalf("reference count %d, want holder only", refs)
	}
	p.podUnlock(pod)
	if err := p.podLock(context.Background(), pod); err != nil {
		t.Fatal(err)
	}
	p.podUnlock(pod)
	p.podsLock.Lock()
	count := len(p.pods)
	p.podsLock.Unlock()
	if count != 0 {
		t.Fatalf("leaked %d locks", count)
	}
}

func TestCanceledPodLockDoesNotCreateEntry(t *testing.T) {
	p := &cniNetworkPlugin{pods: make(map[string]*podLock)}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := p.podLock(ctx, &PodNetwork{Name: "test"}); !errors.Is(err, context.Canceled) {
		t.Fatalf("error = %v", err)
	}
	if len(p.pods) != 0 {
		t.Fatal("canceled acquisition left lock in map")
	}
}

func TestPodLockCancelOneWaiterPreservesOtherWaiter(t *testing.T) {
	p := &cniNetworkPlugin{pods: make(map[string]*podLock)}
	pod := &PodNetwork{Name: "test", Namespace: "ns"}
	if err := p.podLock(context.Background(), pod); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	canceled := make(chan error, 1)
	acquired := make(chan error, 1)
	release := make(chan struct{})
	go func() { canceled <- p.podLock(ctx, pod) }()
	go func() {
		err := p.podLock(context.Background(), pod)
		acquired <- err
		if err == nil {
			<-release
			p.podUnlock(pod)
		}
	}()
	deadline := time.Now().Add(30 * time.Second)
	for {
		p.podsLock.Lock()
		refs := p.pods[buildFullPodName(pod)].refcount
		p.podsLock.Unlock()
		if refs == 3 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("waiters did not enter lock queue")
		}
		runtime.Gosched()
	}
	cancel()
	select {
	case err := <-canceled:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("error %v", err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("canceled waiter blocked")
	}
	select {
	case <-acquired:
		t.Fatal("second waiter acquired while holder retained lock")
	default:
	}
	p.podUnlock(pod)
	select {
	case err := <-acquired:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("remaining waiter did not acquire")
	}
	close(release)
	deadline = time.Now().Add(30 * time.Second)
	for {
		p.podsLock.Lock()
		count := len(p.pods)
		p.podsLock.Unlock()
		if count == 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("remaining waiter did not release")
		}
		runtime.Gosched()
	}
}

func TestPodLockSeparatePodsRemainIndependent(t *testing.T) {
	p := &cniNetworkPlugin{pods: make(map[string]*podLock)}
	a := &PodNetwork{Name: "a", Namespace: "ns"}
	b := &PodNetwork{Name: "b", Namespace: "ns"}
	if err := p.podLock(context.Background(), a); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	if err := p.podLock(ctx, b); err != nil {
		t.Fatalf("different pod blocked: %v", err)
	}
	p.podUnlock(b)
	p.podUnlock(a)
	if len(p.pods) != 0 {
		t.Fatalf("leaked locks: %d", len(p.pods))
	}
}
