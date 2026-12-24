# Native lab credential contract

The control configuration guard requires the 27 credential paths listed in
`producer-credential-paths.json`. This is the output contract of the current
fixed lab producer using kubeadm v1.36.1, `certs all`, and `kubeconfig all`.
It includes CA private keys and administrator kubeconfigs; it is not a claim
that all 27 are the minimum required by every Kubernetes deployment. In
particular, external-CA or other kubeadm configurations can legitimately
produce a different set and are not covered by this lab workflow.

The fixture contains path names only, taken from the retained successful native
producer receipt. The portable contract test runs the producer and consumer
with synthetic credential bytes and stubbed kubeadm/OpenSSL. It checks receipt
handoff and rejection when a producer output is missing; it does not validate
real certificates, kubeadm behavior, credential authenticity, or deployment.
A separate integration test with the pinned real kubeadm is needed to detect
changes to its output or validate cryptographic material. The current producer
and consumer assume their private staging inputs are not concurrently replaced.
