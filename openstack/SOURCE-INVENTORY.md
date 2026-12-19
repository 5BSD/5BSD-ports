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

The Xena forks are not the sources named by the updated Glance and Keystone
releases. No claim is made that those ports carry the fork
changes. Compare source versions and patches before integrating any behavior.
The Nova and Neutron recipes now select upstream OpenStack 2026.2 releases,
not the old forks. Nova adds nmdm XML serialization and connection URI groundwork, but the
historic bhyve driver support and a functioning guest console are not implemented. They
need complete dependency packaging, native integration, and runtime tests.
The socat-manager and console work also needs review.

The three diffs are also saved under `reference/` for review and migration.
They are not in any port's `files/` directory and are not applied by the ports
framework. Each was checked by applying it in reverse against its pinned fork
tip; this checks patch correspondence, not functional behavior.

The older rootwrap recipe's local patches are under reference/legacy-ports.
One replaces enumeration of /proc/self/fd with psutil.open_files(); its ability
to close *all* descriptor types must be established before any reuse. The
other assumes procfs executable links. Neither patch is applied to the current
devel/py-oslo.rootwrap port. Its separate FreeBSD patch uses checked close_range
before reducing RLIMIT_NOFILE; isolated child tests cover inherited pipe, socket,
file and directory descriptors above an already-lowered soft limit, failure to
close, and unprivileged allowed and denied commands. The port was staged with
NO_DEPENDS and a temporary build backend. The normal tree setuptools/pbr
backend emitted a dotted wheel name that the port install target did not find,
and the existing setuptools dependency is currently rejected by the ports
vulnerability audit. Privileged execution, KillFilter, complete dependency
builds and native 5BSD authorization remain unverified.

## Nova and Neutron porting baseline

* Nova 34.1.0 (OpenStack 2026.2) and Neutron 29.0.0 (2026.2) use verified
  PyPI source archive checksums. Both remain BROKEN.
* Direct requirements were mapped to current ports where available. Neutron
  now includes neutron-lib and os-ken; both services require the
  oslo.service threading extra, including the new BROKEN cotyledon port. The
  tree's Pecan port is updated to 1.8.0, while its Python ovs 2.9.0 remains
  below the >3.3.0 requirement. The Open vSwitch binary
  port is 2.17.12, also below the Neutron 2026.2 documented OVS 3.3 baseline.
* The source trees need newer setuptools for PEP 639 license metadata. A
  private, versioned setuptools 80.9.0 build backend avoids replacing the
  tree's system setuptools 63.1.0. Isolated stage builds succeeded using
  it, but installation and a complete dependency build remain unverified.
* neutron-lib 5.0.1 and os-ken 4.2.2 are registered but BROKEN pending
  dependency and runtime validation. os-ken includes Linux-specific VRRP.
* Nova and Neutron stage upstream configuration only as examples, not live
  configuration. Their Linux-oriented rootwrap examples are not an approved
  privilege mechanism. Service accounts, service startup, a native Neutron
  backend and bhyve domain management still need integration.
  The source requires Linux-oriented networking and privilege APIs; existing
  pyroute2 and os-vif port origins do not establish 5BSD runtime support.
* The old Neutron changes which disable database transaction checks remain
  reference-only. No privilege bypass or unreviewed legacy patch is applied.

To compare source requirements against declared direct dependencies, fetch the
five exact service distfiles and run:

    python3.12 tests/check-service-deps.py /usr/obj/5BSD-ports /path/to/distfiles

The checker verifies Glance, Keystone, Nova, Neutron and Placement hashes,
the BROKEN guard,
named dependency coverage and
origin existence, plus the cotyledon threading dependency. It does not check
dependency versions, other extras, transitive dependencies or service behavior.

Placement 16.0.0 uses OpenStack 2026.2 source and remains BROKEN. Its
isolated stage and package-list checks bypassed dependencies. It still needs
service configuration, account, WSGI, database and authentication integration.
The 16.0.0 release removed the `placement-api` WSGI script; its release notes
specify `placement.wsgi.api:application` for servers that accept a Python
module, or a deployment-provided WSGI script for servers that require one.
Some bundled installation documentation still refers to the removed script.
The staged package contains the WSGI module. An isolated loopback test ran it
under Gunicorn 27 with `noauth2` test mode and a temporary SQLite database. It
applied migrations, rejected a request without the test token, and created,
read and deleted a resource provider. The test used temporary PyPI dependencies
(including SQLAlchemy 2.1 and jsonschema 4.17.3, not the tree's versions) and a
staged py-sqlite3 binding; no package dependencies were registered or installed.
`noauth2` does not validate credentials, so this is not a Keystone or security
integration test. The opt-in `tests/test-placement-runtime.py` repeats the test
when supplied a staged site, a SQLite binding and the necessary Python packages.

An earlier isolated Gunicorn 26.2.0 smoke test served a trivial WSGI response
on an inherited TCP listener using `fd://`. Neither test exercises SwitchBoard
activation, process readiness, capability confinement or service deployment.
SwitchBoard listeners are retrieved through `service_activation_socket` and
remain owned by libservice; a service adapter must respect that ownership and
be tested in a guest. See 5BSD-NETWORKING.md for native L2 policy constraints.

Direct declared version bounds and port availability can be checked with:

    python3.12 tests/check-port-versions.py /usr/obj/5BSD-ports

This is a metadata audit, not an installation, upper-constraints check or
runtime compatibility test. It fails while required ports remain BROKEN or
the tree cannot satisfy a declared bound.

Keystone 30.0.0 uses OpenStack 2026.2 source and remains BROKEN. Its
isolated stage, package-list and package creation checks bypassed dependencies.
The federation template uses package sample semantics; installation and
upgrade remain untested. The release removed `keystone-wsgi-admin` and
`keystone-wsgi-public`; its staged WSGI entry point is
`keystone.wsgi.api:application`. A server that requires a script needs a
deployment-provided wrapper. A port patch prevents the WSGI initializer from
parsing its hosting server's command-line arguments; Keystone's management
commands retain their normal argument handling.

An isolated loopback test of the staged port under Gunicorn 27 migrated a
temporary SQLite database, generated temporary keys, bootstrapped an identity,
rejected a wrong password, and issued and validated a token. The opt-in
`tests/test-keystone-runtime.py` repeats this with a staged site, SQLite binding
and required Python dependencies. The test used a temporary Python environment
with PyPI dependencies, including bcrypt 3.2.2 and jsonschema 4.17.3 rather than
the selected tree versions; no dependency packages were registered or installed.
This does not establish packaged startup, production database or key handling,
service confinement, integration with other services, or upgrade behavior.

Pecan 1.8.0 stages with temporary build dependencies; 542 upstream tests
passed and one skipped with a temporary dependency overlay on Python 3.12.
The package was not installed and the py-falcon consumer suite was not run.
See 5BSD-NOVA-BHYVE.md for the remaining compute-driver integration.

Glance 33.0.0 uses OpenStack 2026.2 source and remains BROKEN. Its
isolated stage, package-list and package creation checks bypassed dependencies.
The port selects the Keystone authentication pipeline by default and tests
configuration parsing, but has not run a service or authenticated request.
Glance 33 removed the standalone API server: `glance-api` now exits with an
error, while the staged WSGI entry point is `glance.wsgi.api:application`.
The deployment needs a WSGI server and, where required, its own script wrapper.
Its configuration and metadata examples use package sample semantics;
installation and upgrade behavior remain unverified.

Keystone defaults for token and credential keys, identity domains, SSO and
SAML now use the ports prefix. Before upgrading any installation that relied
on implicit /etc/keystone paths, configure those old paths explicitly or
securely migrate the key material; otherwise existing tokens or encrypted
credentials can become inaccessible. A package upgrade warning is provided,
but no existing-install upgrade or key migration has been tested.

The maintained oslo.config port discovers the prefixed Keystone configuration
in an isolated parser test; a configuration left only under /etc/keystone is
not discovered by that default search. Move it or specify it explicitly.
The temporary WSGI and token test described above does not establish
packaged startup or authentication integration with other services.

Nova now declines several unsupported bhyve capabilities and rejects device
hotplug and volume extension before side effects. Focused extracted-method
tests passed; the platform/type guards remain and no bhyve guest was run.

os-resource-classes and os-traits stage and pass their unittest port targets
with real oslotest (4 and 14 cases) under Python 3.12 and temporary test
dependencies. The traits port fixes an upstream test defined outside its
test class. Full package installation and other Python versions are untested.
