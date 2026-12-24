package server_test

import (
	"github.com/cri-o/cri-o/internal/oci"
	"github.com/cri-o/cri-o/server"
	. "github.com/onsi/ginkgo/v2"
	. "github.com/onsi/gomega"
	v1 "github.com/opencontainers/image-spec/specs-go/v1"
	specs "github.com/opencontainers/runtime-spec/specs-go"
	"github.com/opencontainers/runtime-tools/generate"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
)

var _ = t.Describe("malformed image environment in create setup", func() {
	BeforeEach(func() { beforeEach(); setupSUT() })
	AfterEach(afterEach)
	It("skips invalid image entries and preserves valid values", func() {
		image := &v1.Image{Config: v1.ImageConfig{Env: []string{"BROKEN", "=bad", "EMPTY=", "VALUE=a=b"}}}
		g, err := generate.New("linux")
		Expect(err).NotTo(HaveOccurred())
		root := GinkgoT().TempDir()
		Expect(sut.SetupImageEnvForTest(&g, image, &types.ContainerConfig{}, root)).To(Succeed())
		Expect(g.Config.Process.Env).To(ContainElements("EMPTY=", "VALUE=a=b"))
		Expect(g.Config.Process.Env).NotTo(ContainElement("BROKEN"))
		Expect(g.Config.Process.Env).NotTo(ContainElement("=bad"))
	})
	It("ignores a bare shared CPU key in resource updates", func() {
		ctr := &oci.Container{}
		ctr.SetSpec(&specs.Spec{Process: &specs.Process{Env: []string{"OPENSHIFT_SHARED_CPUS"}}})
		req := &types.UpdateContainerResourcesRequest{Linux: &types.LinuxContainerResources{CpusetCpus: "1"}}
		Expect(server.ReapplySharedCPUsForEnvTest(ctr, req)).To(Succeed())
		Expect(req.Linux.CpusetCpus).To(Equal("1"))
	})

	It("applies CRI overrides to image env during create setup", func() {
		image := &v1.Image{Config: v1.ImageConfig{Env: []string{"BROKEN", "EMPTY=", "VALUE=image=tail", "IMAGE_ONLY=from-image"}}}
		g, err := generate.New("linux")
		Expect(err).NotTo(HaveOccurred())
		config := &types.ContainerConfig{Envs: []*types.KeyValue{{Key: "VALUE", Value: "from-cri=tail"}, {Key: "CRI_ONLY", Value: "from-cri"}}}
		Expect(sut.SetupImageEnvForTest(&g, image, config, GinkgoT().TempDir())).To(Succeed())
		Expect(g.Config.Process.Env).To(ContainElements("EMPTY=", "VALUE=from-cri=tail", "IMAGE_ONLY=from-image", "CRI_ONLY=from-cri"))
		Expect(g.Config.Process.Env).NotTo(ContainElement("BROKEN"))
		Expect(g.Config.Process.Env).NotTo(ContainElement("VALUE=image=tail"))
	})

})
