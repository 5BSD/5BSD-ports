// Native API integration probe; all requests use the isolated loopback fixture.
package main

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

func main() {
	if len(os.Args) != 3 {
		panic("usage: native-api-probe fixture-directory etcd-ready|ready|unauth|create|verify|delete|controllers|namespace-finalized")
	}
	d, phase := os.Args[1], os.Args[2]
	ca, err := os.ReadFile(filepath.Join(d, "ca.crt"))
	must(err)
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(ca) {
		panic("invalid CA")
	}
	config := &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12}
	if phase != "unauth" {
		identity := "admin"
		if phase == "etcd-ready" {
			identity = "etcd-client"
		}
		cert, err := tls.LoadX509KeyPair(filepath.Join(d, identity+".crt"), filepath.Join(d, identity+".key"))
		must(err)
		config.Certificates = []tls.Certificate{cert}
	}
	client := &http.Client{Transport: &http.Transport{TLSClientConfig: config}, Timeout: 10 * time.Second}
	endpoint := "https://127.0.0.1:16443"
	if phase == "etcd-ready" {
		endpoint = "https://127.0.0.1:23793"
	}
	request := func(method, path, body string) (int, []byte, error) {
		req, err := http.NewRequest(method, endpoint+path, bytes.NewBufferString(body))
		if err != nil {
			return 0, nil, err
		}
		if body != "" {
			req.Header.Set("Content-Type", "application/json")
		}
		resp, err := client.Do(req)
		if err != nil {
			return 0, nil, err
		}
		defer resp.Body.Close()
		b, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		return resp.StatusCode, b, err
	}
	check := func(method, path, body string, want int) []byte {
		status, b, err := request(method, path, body)
		must(err)
		if status != want {
			panic(fmt.Sprintf("%s %s status=%d expected=%d body=%s", method, path, status, want, b))
		}
		return b
	}
	const ns = "native-api-test"
	const cm = "/api/v1/namespaces/" + ns + "/configmaps/persistence"
	switch phase {
	case "etcd-ready", "ready":
		path := "/readyz?verbose"
		if phase == "etcd-ready" {
			path = "/health"
		}
		started := time.Now()
		last := ""
		deadline := time.Now().Add(120 * time.Second)
		for {
			status, body, err := request("GET", path, "")
			healthy := err == nil && status == 200
			if phase == "etcd-ready" && healthy {
				var health struct {
					Health string `json:"health"`
				}
				healthy = json.Unmarshal(body, &health) == nil && health.Health == "true"
			}
			observation := fmt.Sprintf("status=%d error=%v body=%s", status, err, body)
			if observation != last {
				fmt.Printf("READINESS phase=%s elapsed=%s %s\n", phase, time.Since(started).Round(time.Millisecond), observation)
				last = observation
			}
			if healthy {
				break
			}
			if time.Now().After(deadline) {
				panic(fmt.Sprintf("%s deadline: %s", phase, observation))
			}
			time.Sleep(2 * time.Second)
		}
		if phase == "etcd-ready" {
			break
		}
		var version struct {
			GitVersion string `json:"gitVersion"`
		}
		must(json.Unmarshal(check("GET", "/version", "", 200), &version))
		if version.GitVersion != "v1.36.1-5bsd.1" {
			panic("unexpected API version: " + version.GitVersion)
		}
	case "unauth":
		check("GET", "/api/v1/namespaces", "", 401)
	case "create":
		check("POST", "/api/v1/namespaces", `{"apiVersion":"v1","kind":"Namespace","metadata":{"name":"native-api-test"}}`, 201)
		created := check("POST", "/api/v1/namespaces/"+ns+"/configmaps", `{"apiVersion":"v1","kind":"ConfigMap","metadata":{"name":"persistence"},"data":{"value":"initial"}}`, 201)
		var obj map[string]any
		must(json.Unmarshal(created, &obj))
		obj["data"] = map[string]string{"value": "before-api-restart"}
		updated, err := json.Marshal(obj)
		must(err)
		check("PUT", cm, string(updated), 200)
	case "verify":
		var obj struct {
			Data map[string]string `json:"data"`
		}
		must(json.Unmarshal(check("GET", cm, "", 200), &obj))
		if obj.Data["value"] != "before-api-restart" {
			panic("persisted ConfigMap value mismatch")
		}
	case "delete":
		check("DELETE", cm, `{"apiVersion":"v1","kind":"DeleteOptions"}`, 200)
		check("GET", cm, "", 404)
	case "controllers":
		// This Node exists only in the isolated test API. No kubelet or workload runs.
		poll := func(label string, f func() bool) {
			deadline := time.Now().Add(90 * time.Second)
			for !f() {
				if time.Now().After(deadline) {
					panic("deadline: " + label)
				}
				time.Sleep(time.Second)
			}
			fmt.Println("CHECK", label)
		}
		poll("controller-and-scheduler-leases", func() bool {
			for _, name := range []string{"kube-controller-manager", "kube-scheduler"} {
				code, body, err := request("GET", "/apis/coordination.k8s.io/v1/namespaces/kube-system/leases/"+name, "")
				if err != nil || code != 200 {
					return false
				}
				var lease struct {
					Spec struct {
						HolderIdentity string `json:"holderIdentity"`
						RenewTime      string `json:"renewTime"`
					} `json:"spec"`
				}
				must(json.Unmarshal(body, &lease))
				if lease.Spec.HolderIdentity == "" || lease.Spec.RenewTime == "" {
					return false
				}
			}
			return true
		})
		poll("default-service-account", func() bool {
			code, _, err := request("GET", "/api/v1/namespaces/"+ns+"/serviceaccounts/default", "")
			return err == nil && code == 200
		})
		const node = "synthetic-binding-target"
		var nodeObj map[string]any
		must(json.Unmarshal(check("POST", "/api/v1/nodes", `{"apiVersion":"v1","kind":"Node","metadata":{"name":"synthetic-binding-target","labels":{"kubernetes.io/os":"freebsd","5bsd.io/test-node":"synthetic"}}}`, 201), &nodeObj))
		nodeObj["status"] = map[string]any{
			"capacity":    map[string]string{"cpu": "2", "memory": "1Gi", "pods": "16"},
			"allocatable": map[string]string{"cpu": "2", "memory": "1Gi", "pods": "16"},
			"conditions":  []map[string]string{{"type": "Ready", "status": "True", "reason": "SyntheticTestOnly", "message": "No kubelet; binding test only", "lastHeartbeatTime": time.Now().UTC().Format(time.RFC3339), "lastTransitionTime": time.Now().UTC().Format(time.RFC3339)}},
		}
		body, err := json.Marshal(nodeObj)
		must(err)
		check("PUT", "/api/v1/nodes/"+node+"/status", string(body), 200)
		const rsPath = "/apis/apps/v1/namespaces/" + ns + "/replicasets"
		const podsPath = "/api/v1/namespaces/" + ns + "/pods"
		var rs map[string]any
		must(json.Unmarshal(check("POST", rsPath, `{"apiVersion":"apps/v1","kind":"ReplicaSet","metadata":{"name":"native-reconcile"},"spec":{"replicas":2,"selector":{"matchLabels":{"app":"native-reconcile"}},"template":{"metadata":{"labels":{"app":"native-reconcile"}},"spec":{"automountServiceAccountToken":false,"nodeSelector":{"5bsd.io/test-node":"synthetic"},"containers":[{"name":"never-run","image":"invalid.example/synthetic-not-executed:v1","resources":{"requests":{"cpu":"10m","memory":"8Mi"}}}]}}}}`, 201), &rs))
		rsUID := rs["metadata"].(map[string]any)["uid"].(string)
		type Pod struct {
			Metadata struct {
				Name              string  `json:"name"`
				DeletionTimestamp *string `json:"deletionTimestamp"`
				OwnerReferences   []struct {
					UID  string `json:"uid"`
					Kind string `json:"kind"`
				} `json:"ownerReferences"`
			} `json:"metadata"`
			Spec struct {
				NodeName string `json:"nodeName"`
			} `json:"spec"`
			Status struct {
				Conditions []struct {
					Type   string `json:"type"`
					Status string `json:"status"`
					Reason string `json:"reason"`
				} `json:"conditions"`
			} `json:"status"`
		}
		listPods := func() []Pod {
			var list struct {
				Items []Pod `json:"items"`
			}
			must(json.Unmarshal(check("GET", podsPath, "", 200), &list))
			return list.Items
		}
		poll("replicaset-two-pods-bound-to-synthetic-node", func() bool {
			pods := listPods()
			if len(pods) != 2 {
				return false
			}
			for _, pod := range pods {
				owned := false
				for _, ref := range pod.Metadata.OwnerReferences {
					if ref.UID == rsUID && ref.Kind == "ReplicaSet" {
						owned = true
					}
				}
				if !owned || pod.Spec.NodeName != node {
					return false
				}
				scheduled := false
				for _, c := range pod.Status.Conditions {
					if c.Type == "PodScheduled" && c.Status == "True" {
						scheduled = true
					}
				}
				if !scheduled {
					return false
				}
			}
			return true
		})
		must(json.Unmarshal(check("GET", rsPath+"/native-reconcile", "", 200), &rs))
		rs["spec"].(map[string]any)["replicas"] = 1
		body, err = json.Marshal(rs)
		must(err)
		check("PUT", rsPath+"/native-reconcile", string(body), 200)
		poll("replicaset-scale-down", func() bool {
			active := 0
			for _, pod := range listPods() {
				if pod.Metadata.DeletionTimestamp == nil {
					active++
				}
			}
			return active == 1
		})
		check("POST", podsPath, `{"apiVersion":"v1","kind":"Pod","metadata":{"name":"no-matching-node"},"spec":{"automountServiceAccountToken":false,"nodeSelector":{"5bsd.io/test-node":"nonexistent"},"containers":[{"name":"never-run","image":"invalid.example/synthetic-not-executed:v1"}]}}`, 201)
		poll("scheduler-rejects-unmatched-selector", func() bool {
			var pod Pod
			must(json.Unmarshal(check("GET", podsPath+"/no-matching-node", "", 200), &pod))
			if pod.Spec.NodeName != "" {
				panic("scheduler ignored node selector")
			}
			for _, c := range pod.Status.Conditions {
				if c.Type == "PodScheduled" && c.Status == "False" && c.Reason == "Unschedulable" {
					return true
				}
			}
			return false
		})
		check("DELETE", rsPath+"/native-reconcile", `{"apiVersion":"v1","kind":"DeleteOptions","propagationPolicy":"Foreground"}`, 200)
		for _, pod := range listPods() {
			code, _, err := request("DELETE", podsPath+"/"+pod.Metadata.Name, `{"apiVersion":"v1","kind":"DeleteOptions","gracePeriodSeconds":0}`)
			must(err)
			if code != 200 && code != 404 {
				panic(fmt.Sprintf("pod delete status=%d", code))
			}
		}
		poll("replicaset-and-pods-removed", func() bool {
			code, _, err := request("GET", rsPath+"/native-reconcile", "")
			return err == nil && code == 404 && len(listPods()) == 0
		})
		check("DELETE", "/api/v1/nodes/"+node, `{"apiVersion":"v1","kind":"DeleteOptions"}`, 200)
		check("GET", "/api/v1/nodes/"+node, "", 404)
	case "namespace-finalized":
		check("DELETE", "/api/v1/namespaces/"+ns, `{"apiVersion":"v1","kind":"DeleteOptions"}`, 200)
		deadline := time.Now().Add(90 * time.Second)
		for {
			code, _, err := request("GET", "/api/v1/namespaces/"+ns, "")
			if err == nil && code == 404 {
				break
			}
			if time.Now().After(deadline) {
				panic("namespace finalization deadline")
			}
			time.Sleep(time.Second)
		}
	default:
		panic("unknown phase")
	}
	fmt.Println("PASS", phase)
}
func must(err error) {
	if err != nil {
		panic(err)
	}
}
