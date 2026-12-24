from setuptools import setup


setup(
    entry_points={
        "neutron.ml2.mechanism_drivers": [
            "5bsd = networking_5bsd.mechanism:FiveBSDMechanismDriver",
        ],
        "console_scripts": [
            "neutron-5bsd-agent = networking_5bsd.service:main",
        ],
    },
)
