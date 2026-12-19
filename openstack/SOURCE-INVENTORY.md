# Historical FreeBSD OpenStack sources

These are research inputs for the 5BSD port, not qualified service packages.
The versions below are from OpenStack Xena, which is end of life. Preserve the
commit IDs when comparing the old work to a maintained OpenStack release.

* Ports recipes: https://github.com/openstack-on-freebsd/openstack at
  `a6e8e7da7ea31ec86550932d7244058a5056872a`.
* Project documentation: https://github.com/openstack-on-freebsd/docs at
  `459626fdf995ecc529ac395212b50e6b5cb053a5`.
* Nova: https://github.com/openstack-on-freebsd/nova, branch
  `stable/xena-freebsd`, tip `37635c3c2ece8632050cb549fc8dc7a0f63aa106`.
  The four project commits follow upstream Xena parent
  `5f1b7d36fbfac5396ce809468528c87cd36b0384`; they modify eight files,
  including libvirt/bhyve domain configuration, host and networking code.
* Neutron: https://github.com/openstack-on-freebsd/neutron, branch
  `xena-freebsd`, tip `cac77a686708cf9bf18a6d5989af2e20c7c47fdb`, parent
  `f6888da60caeda51a121ac890fbd92aa70695d7d`. The fork disables transaction
  and session checks in provisioning code; do not assume that is suitable for
  a 5BSD service.
* Glance: https://github.com/openstack-on-freebsd/glance, branch
  `stable/xena-freebsd`, tip `1554aece5eb8f9de74a5246980eb2c7f87815605`;
  its latest fork commit addresses a Python 3.11 compatibility issue.
* Original documentation includes manual oslo.privsep modifications that
  bypass Linux capability handling on FreeBSD. They are historical evidence,
  not an approved replacement for privilege separation; design and test a
  5BSD-native security model before running the services.

The Xena forks are not the sources named by the imported Glance, Keystone and
Placement port distfiles. No claim is made that those ports carry the fork
changes. Compare source versions and patches before integrating any behavior.
Nova and Neutron need real port recipes, dependency inventories, native
integration, and tests. The socat-manager and console work also needs review.

The three diffs are also saved under `reference/` for review and migration.
They are not in any port's `files/` directory and are not applied by the ports
framework. Each was checked by applying it in reverse against its pinned fork
tip; this checks patch correspondence, not functional behavior.

The older rootwrap recipe's local patches are under reference/legacy-ports.
One replaces enumeration of /proc/self/fd with psutil.open_files(); its ability
to close *all* descriptor types must be established before any reuse. The
other assumes procfs executable links. Neither patch is applied to the current
devel/py-oslo.rootwrap port.
