"""One module per command family. Importing a module registers its parsers.

`ers` and `junos` are the two second-OS-family modules: their parsers are
imported by name and are deliberately NOT in the command registry, because
their commands are spelled like Fabric Engine's. See decision 0032.
"""

from fabric_weft.parsers import (
    config,
    dvr,
    ers,
    interfaces,
    ip,
    isid,
    isis,
    junos,
    lldp,
    mlt,
    optics,
    storage,
    system,
    vlacp,
    vlan,
)

__all__ = [
    "config",
    "dvr",
    "ers",
    "interfaces",
    "ip",
    "isid",
    "isis",
    "junos",
    "lldp",
    "mlt",
    "optics",
    "storage",
    "system",
    "vlacp",
    "vlan",
]
