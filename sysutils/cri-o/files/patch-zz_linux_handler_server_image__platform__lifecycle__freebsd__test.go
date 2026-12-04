--- /dev/null
+++ server/image_platform_lifecycle_freebsd_test.go
@@ -0,0 +1,284 @@
+package server_test
+
+import (
+	"context"
+	"encoding/json"
+	"errors"
+	"github.com/cri-o/cri-o/internal/oci"
+	"github.com/cri-o/cri-o/internal/storage"
+	"github.com/cri-o/cri-o/internal/storage/references"
+	"github.com/cri-o/cri-o/pkg/config"
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+	specs "github.com/opencontainers/image-spec/specs-go/v1"
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"github.com/opencontainers/runtime-tools/generate"
+	"go.podman.io/image/v5/manifest"
+	imageTypes "go.podman.io/image/v5/types"
+	"go.uber.org/mock/gomock"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"os"
+	"path/filepath"
+	"runtime"
+	"strings"
+	"sync"
+	"time"
+)
+
+var _ = t.Describe("Required Linux handler lifecycle", func() {
+	BeforeEach(func() {
+		beforeEach()
+		serverConfig.Runtimes["linux-jail"] = &config.RuntimeHandler{RequiredImageOS: "linux", RuntimePath: "/bin/echo"}
+		setupSUT()
+	})
+	AfterEach(afterEach)
+	loadBoundSandbox := func(omitReceipt ...bool) {
+		bound, err := sut.BindImagePolicyForTest(&types.RunPodSandboxRequest{RuntimeHandler: "linux-jail", Config: &types.PodSandboxConfig{Annotations: map[string]string{"user": "preserved"}}})
+		Expect(err).NotTo(HaveOccurred())
+		var spec rspec.Spec
+		Expect(json.Unmarshal(testManifest, &spec)).To(Succeed())
+		generator := generate.NewFromSpec(&spec)
+		Expect(sut.WriteImagePolicyForTest(&generator, bound.Config.Annotations, bound.RuntimeHandler)).To(Succeed())
+		if len(omitReceipt) > 0 && omitReceipt[0] {
+			delete(generator.Config.Annotations, "io.5bsd.crio.image-policy-receipt")
+		}
+		path := filepath.Join(t.MustTempDir("sandbox-spec"), "config.json")
+		Expect(generator.SaveToFile(path, generate.ExportOptions{})).To(Succeed())
+		saved, err := os.ReadFile(path)
+		Expect(err).NotTo(HaveOccurred())
+		mockDirs(saved)
+		createDummyState()
+		testSandbox, err = sut.LoadSandbox(context.Background(), "sandboxID")
+		Expect(err).NotTo(HaveOccurred())
+		Expect(testSandbox).NotTo(BeNil())
+	}
+	It("starts a persisted Linux sandbox only after verifying its persisted image and policy", func() {
+		loadBoundSandbox()
+		id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("4", 64))
+		Expect(err).NotTo(HaveOccurred())
+		c, err := oci.NewContainer("linuxstart", "linuxstart", t.MustTempDir("start-bundle"), "", map[string]string{}, map[string]string{}, map[string]string{}, "linux", nil, &id, "", &types.ContainerMetadata{}, testSandbox.ID(), false, false, false, "linux-jail", t.MustTempDir("start-dir"), time.Now(), "")
+		Expect(err).NotTo(HaveOccurred())
+		c.SetState(&oci.ContainerState{State: rspec.State{Status: oci.ContainerStateCreated}})
+		c.SetCreated()
+		sut.AddContainer(context.Background(), c)
+		Expect(sut.CtrIDIndex().Add(c.ID())).To(Succeed())
+		sut.Runtime().SetImagePolicyTestRuntime(c, ociRuntimeMock)
+		imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).Return(&storage.ImageResult{ID: id, OCIConfig: &specs.Image{Platform: specs.Platform{OS: "linux", Architecture: runtime.GOARCH}}}, nil)
+		ociRuntimeMock.EXPECT().StartContainer(gomock.Any(), c).Return(nil)
+		ociRuntimeMock.EXPECT().UpdateContainerStatus(gomock.Any(), c).Return(nil)
+		response, err := sut.StartContainer(context.Background(), &types.StartContainerRequest{ContainerId: c.ID()})
+		Expect(err).NotTo(HaveOccurred())
+		Expect(response).NotTo(BeNil())
+	})
+	for _, scenario := range []string{"runtime drift", "policy removed", "missing receipt", "missing image id", "missing image", "wrong image"} {
+		scenario := scenario
+		It("rejects persisted start before runtime: "+scenario, func() {
+			loadBoundSandbox(scenario == "missing receipt")
+			id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("5", 64))
+			Expect(err).NotTo(HaveOccurred())
+			imageID := &id
+			if scenario == "missing image id" {
+				imageID = nil
+			}
+			c, err := oci.NewContainer("rejectstart", "rejectstart", "", "", map[string]string{}, map[string]string{}, map[string]string{}, "linux", nil, imageID, "", &types.ContainerMetadata{}, testSandbox.ID(), false, false, false, "linux-jail", "", time.Now(), "")
+			Expect(err).NotTo(HaveOccurred())
+			c.SetState(&oci.ContainerState{State: rspec.State{Status: oci.ContainerStateCreated}})
+			c.SetCreated()
+			sut.AddContainer(context.Background(), c)
+			Expect(sut.CtrIDIndex().Add(c.ID())).To(Succeed())
+			sut.Runtime().SetImagePolicyTestRuntime(c, ociRuntimeMock)
+			wantError := "sandbox image policy changed or has no persisted receipt"
+			switch scenario {
+			case "runtime drift":
+				serverConfig.Runtimes["linux-jail"].RuntimePath = "/changed"
+			case "policy removed":
+				serverConfig.Runtimes["linux-jail"].RequiredImageOS = ""
+			case "missing receipt":
+				Expect(testSandbox.ImagePolicyReceipt()).To(BeEmpty())
+			case "missing image id":
+				wantError = "required image platform needs persisted image ID"
+			case "missing image":
+				wantError = "persisted image absent"
+				imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).Return(nil, errors.New("persisted image absent"))
+			case "wrong image":
+				wantError = "does not satisfy required linux/"
+				imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).Return(&storage.ImageResult{ID: id, OCIConfig: &specs.Image{Platform: specs.Platform{OS: "freebsd", Architecture: runtime.GOARCH}}}, nil)
+			}
+			// No runtime or storage expectations: an attempted start is a test failure.
+			response, err := sut.StartContainer(context.Background(), &types.StartContainerRequest{ContainerId: c.ID()})
+			Expect(err).To(MatchError(ContainSubstring(wantError)))
+			Expect(response).To(BeNil())
+		})
+	}
+
+	It("persists the production spec and restores enforced policy through LoadSandbox", func() {
+		loadBoundSandbox()
+		Expect(testSandbox.RuntimeHandler()).To(Equal("linux-jail"))
+		Expect(testSandbox.Annotations()).To(Equal(map[string]string{"user": "preserved"}))
+		Expect(testSandbox.ImagePolicyReceipt()).NotTo(BeEmpty())
+		response, err := sut.PodSandboxStatus(context.Background(), &types.PodSandboxStatusRequest{PodSandboxId: testSandbox.ID()})
+		Expect(err).NotTo(HaveOccurred())
+		Expect(response.Status.Annotations).To(Equal(map[string]string{"user": "preserved"}))
+		Expect(response.Status.RuntimeHandler).To(Equal("linux-jail"))
+		listed, err := sut.ListPodSandbox(context.Background(), &types.ListPodSandboxRequest{Filter: &types.PodSandboxFilter{Id: testSandbox.ID()}})
+		Expect(err).NotTo(HaveOccurred())
+		Expect(listed.Items).To(HaveLen(1))
+		Expect(listed.Items[0].Annotations).To(Equal(map[string]string{"user": "preserved"}))
+		Expect(listed.Items[0].RuntimeHandler).To(Equal("linux-jail"))
+		Expect(sut.CheckSandboxImagePolicyForTest(testSandbox)).To(Succeed())
+	})
+	It("rejects an actual resolved native image before any storage creation", func() {
+		loadBoundSandbox()
+		id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("1", 64))
+		Expect(err).NotTo(HaveOccurred())
+		imageServerMock.EXPECT().HeuristicallyTryResolvingStringAsIDPrefix("native-image").Return(&id)
+		imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).Return(&storage.ImageResult{ID: id, OCIConfig: &specs.Image{Platform: specs.Platform{OS: "freebsd", Architecture: runtime.GOARCH}, Config: specs.ImageConfig{Entrypoint: []string{"/pause"}}}}, nil)
+		// No runtimeServerMock.CreateContainer expectation: any side effect fails.
+		err = sut.ResolveImagePolicyForTest(context.Background(), &types.ContainerConfig{Metadata: &types.ContainerMetadata{Name: "native-rejected"}, Image: &types.ImageSpec{Image: "native-image"}}, &types.PodSandboxConfig{}, testSandbox)
+		Expect(err).To(MatchError(ContainSubstring("does not satisfy required linux/")))
+	})
+	It("rejects native digest at actual CreateContainer without storage creation", func() {
+		loadBoundSandbox()
+		id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("3", 64))
+		Expect(err).NotTo(HaveOccurred())
+		imageServerMock.EXPECT().HeuristicallyTryResolvingStringAsIDPrefix("native-digest").Return(&id)
+		imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).Return(&storage.ImageResult{ID: id, OCIConfig: &specs.Image{Platform: specs.Platform{OS: "freebsd", Architecture: runtime.GOARCH}}}, nil)
+		response, err := sut.CreateContainer(context.Background(), &types.CreateContainerRequest{PodSandboxId: testSandbox.ID(), SandboxConfig: &types.PodSandboxConfig{Metadata: &types.PodSandboxMetadata{Name: "pod", Namespace: "test", Uid: "pod"}}, Config: &types.ContainerConfig{Metadata: &types.ContainerMetadata{Name: "native-rejected"}, Image: &types.ImageSpec{Image: "native-digest"}, Linux: &types.LinuxContainerConfig{SecurityContext: &types.LinuxContainerSecurityContext{}}}})
+		Expect(response).To(BeNil())
+		Expect(err).To(MatchError(ContainSubstring("does not satisfy required linux/")))
+	})
+	It("rejects image volumes at actual CreateContainer before image or storage access", func() {
+		loadBoundSandbox()
+		response, err := sut.CreateContainer(context.Background(), &types.CreateContainerRequest{PodSandboxId: testSandbox.ID(), SandboxConfig: &types.PodSandboxConfig{Metadata: &types.PodSandboxMetadata{}}, Config: &types.ContainerConfig{Metadata: &types.ContainerMetadata{Name: "volume"}, Image: &types.ImageSpec{Image: "unread"}, Mounts: []*types.Mount{{Image: &types.ImageSpec{Image: "unread-volume"}}}}})
+		Expect(response).To(BeNil())
+		Expect(err).To(MatchError(ContainSubstring("image volumes unsupported")))
+	})
+	It("passes native pause through actual RunPodSandbox infrastructure storage path", func() {
+		reached := errors.New("native pause accepted; stop before runtime mutation")
+		runtimeServerMock.EXPECT().CreatePodSandbox(gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any()).Return(storage.ContainerInfo{Dir: t.MustTempDir("pause-dir"), RunDir: t.MustTempDir("pause-run"), Config: &specs.Image{Platform: specs.Platform{OS: "freebsd", Architecture: runtime.GOARCH}, Config: specs.ImageConfig{Entrypoint: []string{"/pause"}}}}, nil)
+		runtimeServerMock.EXPECT().StartContainer(gomock.Any()).Return("", reached)
+		runtimeServerMock.EXPECT().DeleteContainer(gomock.Any(), gomock.Any()).Return(nil)
+		_, err := sut.RunPodSandbox(context.Background(), &types.RunPodSandboxRequest{RuntimeHandler: "linux-jail", Config: &types.PodSandboxConfig{Metadata: &types.PodSandboxMetadata{Name: "native-pause", Namespace: "test", Uid: "native-pause"}, LogDirectory: t.MustTempDir("pause-log"), Linux: &types.LinuxPodSandboxConfig{SecurityContext: &types.LinuxSandboxSecurityContext{NamespaceOptions: &types.NamespaceOption{Network: types.NamespaceMode_NODE, Pid: types.NamespaceMode_NODE, Ipc: types.NamespaceMode_NODE}}}}})
+		Expect(err).To(MatchError(ContainSubstring(reached.Error())))
+	})
+	It("preserves default destination platform overrides and constrains dedicated Linux pulls", func() {
+		candidate, err := references.ParseRegistryImageReferenceFromOutOfProcessData("docker.io/library/platform:latest")
+		Expect(err).NotTo(HaveOccurred())
+		serverConfig.SystemContext.OSChoice = "freebsd"
+		serverConfig.SystemContext.ArchitectureChoice = "arm64"
+		serverConfig.SystemContext.VariantChoice = "v8"
+		for _, required := range []string{"", "linux"} {
+			required := required
+			imageServerMock.EXPECT().PullImage(gomock.Any(), candidate, gomock.Any()).DoAndReturn(func(_ context.Context, _ storage.RegistryImageReference, options *storage.ImageCopyOptions) (storage.RegistryImageReference, error) {
+				wantOS, wantArch, wantVariant := "freebsd", "arm64", "v8"
+				if required != "" {
+					wantOS, wantArch, wantVariant = "linux", runtime.GOARCH, ""
+				}
+				Expect(options.DestinationCtx.OSChoice).To(Equal(wantOS))
+				Expect(options.DestinationCtx.ArchitectureChoice).To(Equal(wantArch))
+				Expect(options.DestinationCtx.VariantChoice).To(Equal(wantVariant))
+				return candidate, nil
+			})
+			_, err = sut.PullCandidatePolicyForTest(context.Background(), &imageTypes.SystemContext{OSChoice: "linux", ArchitectureChoice: "riscv64", VariantChoice: "source-variant"}, candidate, required)
+			Expect(err).NotTo(HaveOccurred())
+		}
+		Expect(serverConfig.SystemContext.OSChoice).To(Equal("freebsd"))
+		Expect(serverConfig.SystemContext.ArchitectureChoice).To(Equal("arm64"))
+		Expect(serverConfig.SystemContext.VariantChoice).To(Equal("v8"))
+	})
+
+	It("uses the actual mixed-index selector and separates simultaneous default and Linux pulls", func() {
+		candidate, err := references.ParseRegistryImageReferenceFromOutOfProcessData("docker.io/library/mixed:latest")
+		Expect(err).NotTo(HaveOccurred())
+		nativeID, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("1", 64))
+		Expect(err).NotTo(HaveOccurred())
+		linuxID, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("2", 64))
+		Expect(err).NotTo(HaveOccurred())
+		nativeRef, err := references.ParseRegistryImageReferenceFromOutOfProcessData("docker.io/library/mixed@sha256:" + strings.Repeat("1", 64))
+		Expect(err).NotTo(HaveOccurred())
+		linuxRef, err := references.ParseRegistryImageReferenceFromOutOfProcessData("docker.io/library/mixed@sha256:" + strings.Repeat("2", 64))
+		Expect(err).NotTo(HaveOccurred())
+		descriptor := func(os, digit string) map[string]any {
+			return map[string]any{"mediaType": "application/vnd.oci.image.manifest.v1+json", "size": 100, "digest": "sha256:" + strings.Repeat(digit, 64), "platform": map[string]string{"os": os, "architecture": runtime.GOARCH}}
+		}
+		blob, err := json.Marshal(map[string]any{"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": []map[string]any{descriptor("linux", "2"), descriptor("freebsd", "1")}})
+		Expect(err).NotTo(HaveOccurred())
+		index, err := manifest.ListFromBlob(blob, "application/vnd.oci.image.index.v1+json")
+		Expect(err).NotTo(HaveOccurred())
+		entered := make(chan string, 2)
+		release := make(chan struct{})
+		var once sync.Once
+		defer once.Do(func() { close(release) })
+		imageServerMock.EXPECT().CandidatesForPotentiallyShortImageName(gomock.Any(), "mixed").Return([]storage.RegistryImageReference{candidate}, nil).Times(2)
+		imageServerMock.EXPECT().PullImage(gomock.Any(), candidate, gomock.Any()).DoAndReturn(func(_ context.Context, _ storage.RegistryImageReference, options *storage.ImageCopyOptions) (storage.RegistryImageReference, error) {
+			selected, err := index.ChooseInstance(options.SourceCtx)
+			if err != nil {
+				return storage.RegistryImageReference{}, err
+			}
+			entered <- options.SourceCtx.OSChoice
+			select {
+			case <-release:
+			case <-time.After(60 * time.Second):
+				return storage.RegistryImageReference{}, errors.New("pull fixture release deadline")
+			}
+			if selected.String() == "sha256:"+strings.Repeat("2", 64) {
+				return linuxRef, nil
+			}
+			return nativeRef, nil
+		}).Times(2)
+		imageServerMock.EXPECT().ImageStatusByName(gomock.Any(), nativeRef).Return(&storage.ImageResult{ID: nativeID}, nil)
+		imageServerMock.EXPECT().ImageStatusByName(gomock.Any(), linuxRef).Return(&storage.ImageResult{ID: linuxID}, nil)
+		imageServerMock.EXPECT().HeuristicallyTryResolvingStringAsIDPrefix(linuxID.IDStringForOutOfProcessConsumptionOnly()).Return(&linuxID)
+		imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), linuxID).Return(&storage.ImageResult{ID: linuxID, OCIConfig: &specs.Image{Platform: specs.Platform{OS: "linux", Architecture: runtime.GOARCH}}}, nil)
+		type result struct {
+			handler  string
+			response *types.PullImageResponse
+			err      error
+		}
+		done := make(chan result, 2)
+		var workers sync.WaitGroup
+		defer func() {
+			once.Do(func() { close(release) })
+			stopped := make(chan struct{})
+			go func() { workers.Wait(); close(stopped) }()
+			select {
+			case <-stopped:
+			case <-time.After(60 * time.Second):
+				Fail("pull fixture workers did not stop")
+			}
+		}()
+		for _, handler := range []string{"", "linux-jail"} {
+			workers.Add(1)
+			go func(handler string) {
+				defer workers.Done()
+				defer GinkgoRecover()
+				response, err := sut.PullImage(context.Background(), &types.PullImageRequest{Image: &types.ImageSpec{Image: "mixed", RuntimeHandler: handler}})
+				done <- result{handler, response, err}
+			}(handler)
+		}
+		got := map[string]bool{}
+		for i := 0; i < 2; i++ {
+			select {
+			case os := <-entered:
+				got[os] = true
+			case <-time.After(60 * time.Second):
+				Fail("both policy-distinct pulls did not enter; possible wrong coalescing")
+			}
+		}
+		Expect(got).To(Equal(map[string]bool{"": true, "linux": true}))
+		once.Do(func() { close(release) })
+		for i := 0; i < 2; i++ {
+			select {
+			case r := <-done:
+				Expect(r.err).NotTo(HaveOccurred())
+				want := nativeID
+				if r.handler != "" {
+					want = linuxID
+				}
+				Expect(r.response.ImageRef).To(Equal(want.IDStringForOutOfProcessConsumptionOnly()))
+			case <-time.After(60 * time.Second):
+				Fail("pull completion deadline")
+			}
+		}
+	})
+})
