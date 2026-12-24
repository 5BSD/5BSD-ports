package server

import (
	"reflect"
	"testing"

	v1 "github.com/opencontainers/image-spec/specs-go/v1"
	"github.com/opencontainers/runtime-tools/generate"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
)

func TestAddImageAndCRIEnvMalformed(t *testing.T) {
	image := &v1.Image{Config: v1.ImageConfig{Env: []string{"BROKEN", "=bad", "EMPTY=", "VALUE=a=b", "OVERRIDE=image"}}}
	for _, tc := range []struct {
		name string
		kube []*types.KeyValue
		want []string
	}{
		{"nil kube env", nil, []string{"EMPTY=", "VALUE=a=b", "OVERRIDE=image"}},
		{"kube override", []*types.KeyValue{{Key: "OVERRIDE", Value: "kube"}}, []string{"OVERRIDE=kube", "EMPTY=", "VALUE=a=b"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			g, err := generate.New("linux")
			if err != nil {
				t.Fatal(err)
			}
			g.Config.Process.Env = nil
			addImageAndCRIEnv(&g, image, tc.kube)
			if !reflect.DeepEqual(g.Config.Process.Env, tc.want) {
				t.Fatalf("env = %#v; want %#v", g.Config.Process.Env, tc.want)
			}
		})
	}
}
