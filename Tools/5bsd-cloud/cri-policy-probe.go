package main

// A native lab client for an explicit allowlist of CRI operations. This does
// not implement or simulate runtime behavior. Build against the reviewed full
// vendored CRI-O module, never a replacement module.
import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
	"io"
	cri "k8s.io/cri-api/pkg/apis/runtime/v1"
	"net"
	"os"
	"runtime"
	"time"
)

type request struct {
	RPC     string          `json:"rpc"`
	Request json.RawMessage `json:"request"`
	Timeout int             `json:"timeout"`
}
type response struct {
	Response json.RawMessage `json:"response,omitempty"`
	Error    string          `json:"error,omitempty"`
	Code     string          `json:"code,omitempty"`
}

func main() {
	if runtime.GOOS != "freebsd" {
		panic("native FreeBSD lab probe required")
	}
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, 1048577))
	if err != nil || len(raw) > 1048576 {
		panic("invalid bounded input")
	}
	var call request
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err = dec.Decode(&call); err != nil {
		panic(err)
	}
	if dec.Decode(new(any)) != io.EOF {
		panic("trailing input")
	}
	if call.Timeout < 1 || call.Timeout > 600 {
		panic("timeout must be 1..600 seconds")
	}
	var in, out proto.Message
	switch call.RPC {
	case "RunPodSandbox":
		in = &cri.RunPodSandboxRequest{}
		out = &cri.RunPodSandboxResponse{}
	case "PodSandboxStatus":
		in = &cri.PodSandboxStatusRequest{}
		out = &cri.PodSandboxStatusResponse{}
	case "ListPodSandbox":
		in = &cri.ListPodSandboxRequest{}
		out = &cri.ListPodSandboxResponse{}
	case "StopPodSandbox":
		in = &cri.StopPodSandboxRequest{}
		out = &cri.StopPodSandboxResponse{}
	case "RemovePodSandbox":
		in = &cri.RemovePodSandboxRequest{}
		out = &cri.RemovePodSandboxResponse{}
	case "CreateContainer":
		in = &cri.CreateContainerRequest{}
		out = &cri.CreateContainerResponse{}
	case "StartContainer":
		in = &cri.StartContainerRequest{}
		out = &cri.StartContainerResponse{}
	case "ContainerStatus":
		in = &cri.ContainerStatusRequest{}
		out = &cri.ContainerStatusResponse{}
	case "ListContainers":
		in = &cri.ListContainersRequest{}
		out = &cri.ListContainersResponse{}
	case "StopContainer":
		in = &cri.StopContainerRequest{}
		out = &cri.StopContainerResponse{}
	case "RemoveContainer":
		in = &cri.RemoveContainerRequest{}
		out = &cri.RemoveContainerResponse{}
	case "ExecSync":
		in = &cri.ExecSyncRequest{}
		out = &cri.ExecSyncResponse{}
	case "PullImage":
		in = &cri.PullImageRequest{}
		out = &cri.PullImageResponse{}
	case "ImageStatus":
		in = &cri.ImageStatusRequest{}
		out = &cri.ImageStatusResponse{}
	case "ListImages":
		in = &cri.ListImagesRequest{}
		out = &cri.ListImagesResponse{}
	case "Status":
		in = &cri.StatusRequest{}
		out = &cri.StatusResponse{}
	default:
		panic("RPC not allowed")
	}
	if err = protojson.Unmarshal(call.Request, in); err != nil {
		panic(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(call.Timeout)*time.Second)
	defer cancel()
	conn, err := grpc.NewClient("passthrough:///var/run/crio/crio.sock", grpc.WithTransportCredentials(insecure.NewCredentials()), grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", "/var/run/crio/crio.sock")
	}))
	if err != nil {
		panic(err)
	}
	defer conn.Close()
	service := "runtime.v1.RuntimeService"
	if call.RPC == "PullImage" || call.RPC == "ImageStatus" || call.RPC == "ListImages" {
		service = "runtime.v1.ImageService"
	}
	err = conn.Invoke(ctx, "/"+service+"/"+call.RPC, in, out)
	result := response{}
	if err != nil {
		result.Error = err.Error()
		result.Code = status.Code(err).String()
	} else {
		result.Response, err = protojson.MarshalOptions{EmitUnpopulated: true}.Marshal(out)
		if err != nil {
			panic(err)
		}
	}
	encoded, err := json.Marshal(result)
	if err != nil || len(encoded) > 4194304 {
		panic("response exceeds bound")
	}
	fmt.Println(string(encoded))
}
