package server_test

import (
	"context"
	"go.uber.org/mock/gomock"
	"sync"
	"time"

	"github.com/cri-o/cri-o/internal/oci"
	. "github.com/onsi/ginkgo/v2"
	. "github.com/onsi/gomega"
	specs "github.com/opencontainers/runtime-spec/specs-go"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
)

var _ = t.Describe("resource update container store identity", func() {
	BeforeEach(func() { beforeEach(); setupSUT() })
	AfterEach(afterEach)
	It("does not put an infra container into the workload store", func() {
		infra, err := oci.NewContainer("resource-infra", "", "", "", nil, nil, nil, "", nil, nil, "", &types.ContainerMetadata{Name: "infra"}, "pod", false, false, false, "", "", time.Now(), "")
		Expect(err).NotTo(HaveOccurred())
		infra.SetSpec(&specs.Spec{})
		infra.SetCreated()
		sut.AddInfraContainer(context.Background(), infra)
		shares := uint64(1024)
		sut.UpdateContainerLinuxResources(infra, &specs.LinuxResources{CPU: &specs.LinuxCPU{Shares: &shares}, Memory: &specs.LinuxMemory{}})
		Expect(sut.GetInfraContainer(context.Background(), infra.ID())).To(BeIdenticalTo(infra))
		Expect(sut.GetContainer(context.Background(), infra.ID())).To(BeNil())
		listed, err := sut.ListContainers(context.Background(), &types.ListContainersRequest{})
		Expect(err).NotTo(HaveOccurred())
		for _, c := range listed.GetContainers() {
			Expect(c.Id).NotTo(Equal(infra.ID()))
		}
		Expect(*infra.Spec().Linux.Resources.CPU.Shares).To(Equal(shares))
	})
	It("does not resurrect a removed workload when an update publishes late", func() {
		Expect(sut.AddSandbox(context.Background(), testSandbox)).To(Succeed())
		testContainer.SetSpec(&specs.Spec{})
		sut.AddContainer(context.Background(), testContainer)
		Expect(sut.GetContainer(context.Background(), testContainer.ID())).To(BeIdenticalTo(testContainer))
		initialShares := uint64(512)
		sut.UpdateContainerLinuxResources(testContainer, &specs.LinuxResources{CPU: &specs.LinuxCPU{Shares: &initialShares}, Memory: &specs.LinuxMemory{}})
		Expect(*sut.GetContainer(context.Background(), testContainer.ID()).Spec().Linux.Resources.CPU.Shares).To(Equal(initialShares))
		sut.ContainerServer.RemoveContainer(context.Background(), testContainer)
		Expect(sut.GetContainer(context.Background(), testContainer.ID())).To(BeNil())
		shares := uint64(1024)
		sut.UpdateContainerLinuxResources(testContainer, &specs.LinuxResources{CPU: &specs.LinuxCPU{Shares: &shares}, Memory: &specs.LinuxMemory{}})
		Expect(sut.GetContainer(context.Background(), testContainer.ID())).To(BeNil())
	})
	It("does not overwrite a replacement when an in-flight runtime update finishes", func() {
		Expect(sut.AddSandbox(context.Background(), testSandbox)).To(Succeed())
		testContainer.SetSpec(&specs.Spec{})
		testContainer.SetCreated()
		sut.AddContainer(context.Background(), testContainer)
		entered, release := make(chan struct{}), make(chan struct{})
		var once sync.Once
		finish := func() { once.Do(func() { close(release) }) }
		defer finish()
		result := make(chan error, 1)
		sut.Runtime().SetImagePolicyTestRuntime(testContainer, ociRuntimeMock)
		ociRuntimeMock.EXPECT().UpdateContainer(gomock.Any(), testContainer, gomock.Any()).DoAndReturn(func(context.Context, *oci.Container, *specs.LinuxResources) error {
			close(entered)
			<-release
			return nil
		}).Times(1)
		shares := uint64(1024)
		resources := &specs.LinuxResources{CPU: &specs.LinuxCPU{Shares: &shares}, Memory: &specs.LinuxMemory{}}
		go func() {
			result <- sut.UpdateContainerResourceStateForIdentityTest(context.Background(), testContainer, resources)
		}()
		Eventually(entered, "60s").Should(Receive())
		sut.ContainerServer.RemoveContainer(context.Background(), testContainer)
		replacement, err := oci.NewContainer(testContainer.ID(), "replacement", "", "", nil, nil, nil, "", nil, nil, "", &types.ContainerMetadata{Name: "replacement"}, testSandbox.ID(), false, false, false, "", "", time.Now(), "")
		Expect(err).NotTo(HaveOccurred())
		replacement.SetSpec(&specs.Spec{})
		replacement.SetCreated()
		sut.AddContainer(context.Background(), replacement)
		Expect(sut.GetContainer(context.Background(), replacement.ID())).To(BeIdenticalTo(replacement))
		finish()
		Eventually(result, "60s").Should(Receive(BeNil()))
		Expect(sut.GetContainer(context.Background(), replacement.ID())).To(BeIdenticalTo(replacement))
		listed, err := sut.ListContainers(context.Background(), &types.ListContainersRequest{})
		Expect(err).NotTo(HaveOccurred())
		Expect(listed.GetContainers()).To(HaveLen(1))
		Expect(listed.GetContainers()[0].GetMetadata().GetName()).To(Equal("replacement"))
	})

})
