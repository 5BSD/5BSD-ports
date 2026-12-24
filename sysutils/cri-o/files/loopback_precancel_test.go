package ocicni

import (
	"context"
	"errors"
	"testing"
)

func TestLoopbackInitializationPreCanceledAllPlatforms(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := bringUpLoopbackWithContext(ctx, "invalid-netns"); !errors.Is(err, context.Canceled) {
		t.Fatalf("got %v, want canceled without accessing namespace", err)
	}
}
