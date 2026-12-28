"""Adversarial contract for the closed historic updater bridge allow-list.

The bridge implementation exposes two deliberately small, data-only seams:

``historic_compatibility_pins()`` returns the immutable, JSON-like pin ledger
and ``historic_compatibility_for(evidence)`` returns a pin name only for a
complete *installed-source* identity.  The latter must return ``None`` for
every near miss; it is not an ancestry, version, or best-effort compatibility
detector.  Filesystem/Git collection belongs to the bridge, while this module
keeps the authorization policy independently frozen and easy to audit.

The separate existing-inputs cohort uses the equivalent
``historic_missing_migrator_pins()`` and
``historic_missing_migrator_for(evidence)`` seams.  It must not be folded into
the manifestless ledger: its policy and transition inputs already exist and
must be proven exact before the bridge can use an in-memory compatibility view.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from core.update import apply_update
from scripts import dex_update_bridge as bridge

# Combined trees from before the annotated v1.20.1 tag. Public semantic tags
# in this era were later deleted, so the ledger records the closed commit and
# ``tag_object`` is ``None``. These four identities stay a separate table so
# the original 13-entry v1.20.1–v1.61.0 set cannot grow by accident.
_PRE_V1201_MANIFESTLESS_MISSING_MIGRATOR = {
    "v1.0.0": {
        "tag_object": None,
        "commit": "2148bf67fa42603c487eb0a5b4b781f52fe04dfe",
        "tree": "b8181b1e308c0a6534a3125cd8aa997ce577d8e3",
        "package_blob": "8ec62ecd6951b869fea6c4437628d6aede8f08fa",
    },
    "v1.18.1": {
        "tag_object": None,
        "commit": "38d7fa49fc54d5bb634667650a7cfe8af8b9000d",
        "tree": "cc43f7f0b229a90709ee4a6feb796f984688d0f8",
        "package_blob": "4679a8a1dbf2e67b10d0db31d7433994285a9de7",
    },
    "dist/release/v1.18.1-db9382a": {
        "tag_object": None,
        "commit": "db9382adaafc23f38ec9f90f0c9e0d2cd9738d36",
        "tree": "228a064993cba1c33a31e4fb43894d5342cd4f37",
        "package_blob": "5bf4773e17a43877d6231575f3361ecc2dcd802a",
    },
    "v1.20.0": {
        "tag_object": None,
        "commit": "9e092f1019f159aa09a014dc2b1a8a65b59afd44",
        "tree": "e32599cba8125c20517e53f554be6b2776d103ff",
        "package_blob": "fc1aec814a7c787453a0b423d0be2064c2656600",
    },
}

_PRE_V1201_SHIPPED_SYMLINK_TAGS = (
    "dist/release/v1.18.1-db9382a",
    "v1.20.0",
)

# These are independent historical Git identities.  A ``None`` value is part
# of the identity: it means that the historical tree did *not* ship that
# input, not that a nearby release may supply it.
_MANIFESTLESS_MISSING_MIGRATOR = {
    "v1.20.1": {
        "tag_object": "3f7338dbe21ec98c015a3c8417d037cdd51b517d",
        "commit": "9e6f35d3282cb354008a4e7372b1cdb1d469ad3d",
        "tree": "b781bb94e417b2873d057a5a417d8c666a360bca",
        "package_blob": "524e4fc38b6ef0b266776fd52023e41e603fa4a1",
    },
    "v1.49.0": {
        "tag_object": None,
        "commit": "930adabf3e88b6534b3c90a9ad386151c1e291e4",
        "tree": "0a153375382907fd25a68d7c1845851d0d1f9946",
        "package_blob": "32c22a6a13f1444beb8ce62a30ce6309b70244be",
    },
    "v1.51.0": {
        "tag_object": None,
        "commit": "c8069c90c1715bc7a10aced19ef95e3657089bfd",
        "tree": "8129f1a2d66a6a9d412cb6a3d919af725b160e6f",
        "package_blob": "887ddacba2ff3e99b4293c50b522b112e8e7b8e0",
    },
    "v1.52.0": {
        "tag_object": None,
        "commit": "0b843163815dab2bd9d0d4797a70f7c59864e76f",
        "tree": "faebf21f5c14dc10a2ac9b28856040425e6a24a8",
        "package_blob": "34227d365e65fde32a61830c0b77cd6331fb3e7b",
    },
    "v1.53.0": {
        "tag_object": None,
        "commit": "a0bbd82d4a7c825b94c2e5467d3d34f8f2129280",
        "tree": "59a50aba122ef8213544dc99ba36fd19cc78b5c1",
        "package_blob": "d21587d1eb2e23562428fa72d4d7fb9e0a586b97",
    },
    "v1.54.0": {
        "tag_object": None,
        "commit": "3956d3710645492975d66f8f481c806c72533453",
        "tree": "ce724d55e677ef126a5f1ed4aa03f48236379327",
        "package_blob": "113903345c57bf43ad4c2f991af866f0e1183da9",
    },
    "v1.55.0": {
        "tag_object": None,
        "commit": "a023581a86b56ef97577513092001ea565832e17",
        "tree": "754789c0721bcb9bd82f43055afa8f09be0fda28",
        "package_blob": "2b1c2330ad98ca6ca85fb3319a59d7b6835f8368",
    },
    "v1.56.0": {
        "tag_object": None,
        "commit": "69505741999ab493f4f23733e33a9ffb2395c4bf",
        "tree": "255083281de057f9dd07bdfe2c3e94be1e1de5ce",
        "package_blob": "90bbdde25254fd3a9ceb3c4221337d9b3b39008f",
    },
    "v1.57.0": {
        "tag_object": None,
        "commit": "e5220bf72689e4434697aaa06978cac31cc9d5ee",
        "tree": "68af3dbebc0cbac8699dfa6d9fecf41b11852785",
        "package_blob": "f6e66582be2bd845ebc6bdf3e7166ada6a4c0d1b",
    },
    "v1.58.0": {
        "tag_object": None,
        "commit": "b001eb4048d413e1c68213f83b2c3ca2ad818a17",
        "tree": "da2ee15b6490452d85eaf8a7fd883f92b743bea9",
        "package_blob": "d25d36733053bd92f7f6d86fae9e0a887adb0bbc",
    },
    "v1.59.0": {
        "tag_object": None,
        "commit": "f3a4413d6a1bc245250e23b4f5868953620b7237",
        "tree": "9ecb0a55dd44c16b82a06ac1a02a1ee1a872607e",
        "package_blob": "5cf1c327e9eec8c42d578c3da9bb6520f7b5fe18",
    },
    "v1.60.0": {
        "tag_object": None,
        "commit": "6c986d80280e15af26b9cc4412c4578461b916db",
        "tree": "6906f751bbb058db9bd4aee01e745459661c7131",
        "package_blob": "7bbc92cdcfc2fd023861fb30d474e129f885913a",
    },
    "v1.61.0": {
        "tag_object": None,
        "commit": "b7c74d877b2aca4cb70ab343173f444feca612d0",
        "tree": "0dda073b96be4955312445a089c625cc902738ca",
        "package_blob": "884cf4421e2c3d74a8717f707fd3ac83c4bbc8fb",
    },
}

_V175_OMISSIONS = (
    "core/customization_migration/__init__.py",
    "core/customization_migration/inventory.py",
    "core/customization_migration/model.py",
    "core/customization_migration/planning.py",
    "core/customization_migration/references.py",
    "core/customization_migration/report.py",
    "core/customization_migration/service.py",
    "core/tests/test_customization_assessment.py",
    "core/tests/test_customization_assessment_doctor.py",
    "core/tests/test_customization_assessment_planning.py",
    "core/tests/test_lifecycle_topology_migration.py",
    "docs/customization-migration-threat-model.md",
    "docs/plans/2026-07-24-customization-migration-mcp.md",
)

_NATIVE_MIGRATOR_TRANSPORT = {
    "dist/release/v1.63.0-08ce719": {
        "tag_object": "492b56c53dbe469dcac93c7d9a85081026f04132",
        "commit": "08ce719d595809808e202fa4a7a5fbc68c1b5257",
        "tree": "87467beec1c11e91ff1bc27223d310b32b9b4978",
    },
    "dist/release/v1.63.0-2f006c9": {
        "tag_object": "25e579ea946e8b493fcec0d2e49aec5cdb9c1141",
        "commit": "2f006c95adcb566ee6ce881ffb534628ade49d02",
        "tree": "cfe29096d001d08ba77a9a649c9999d40f250c6e",
    },
    "dist/release/v1.63.0-9a0660f": {
        "tag_object": "d5123c4438c97b5c0e630dddad049f66389d3bc7",
        "commit": "9a0660f785b4f6d0c15ab3a77b346bb522e80eb7",
        "tree": "d4bc25fed1798db4e362506b60627da4b4fa97ad",
    },
    "dist/release/v1.63.0-9dc6e3d": {
        "tag_object": "05553ca6f04a2b89a3efbbea9d4901c63b74ae1f",
        "commit": "9dc6e3dfafd75b23c40607171787bd028099f6d1",
        "tree": "582bef8eebf62d171c63354b5cf4c618f2ac5593",
    },
}

_V161_RETIRED_MANIFEST_RELEASE = bridge.HistoricReleasePin(
    "dist/release/v1.61.0-774437a",
    "d1325426421fc0228865b2a64c8e780f2b8056ed",
    "tag",
    "774437aadfdb85bf834e2c2e1eacca6488364c18",
    "c3a71ece867e43c88dd30b8166c6087da2b344f2",
    "1.61.0",
    "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
    "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
)

_V161_RETIRED_MANIFEST_NAMES = (
    "dist/release/v1.61.0-774437a",
    "dist/release/v1.61.0-1ec1387",
)

_V161_RETIRED_MANIFEST_PIN_ATTRIBUTES = (
    "V161_RETIRED_MANIFEST_RELEASE",
    "V161_EARLY_RETIRED_MANIFEST_RELEASE",
)

_COMMON_NATIVE_MIGRATOR = {
    "package_blob": "036655ee0687f89a309b6ac18e763996e719695c",
    "policy_blob": "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
    "transition_blob": "91069155a2b5d14409d927af8708556f424740bd",
    "migrator_blob": "57da3fa834ed1f9069f0187dd19b3e3e6f5b5580",
    "install_blob": "f1ce82fa657786a3b9cae0526a8a8757531f6f39",
}


# This is intentionally a *separate* failure class from the 13 manifestless
# semantic releases above.  These are the precise 13 historic installations
# that retained policy + transition inputs but not the topology migrator.  The
# table comes from the sealed 170-case breadth summary and the production
# bridge's closed ``MissingMigratorPin`` tuples.  A release must match its own
# release identity *and* its own existing-input tuple; no tuple is a generic
# migration permission.
_MISSING_MIGRATOR_FAILURES = (
    (
        "dist/release/v1.61.0-03c33d3",
        "b278bc51278c5b141dd65883fec920c8cb92d17a",
        "03c33d3c956557d1077ae2606168732a2c05bfb0",
        "f4e950f8266bd770ff99ce59f4b0de02ae8f2e19",
        "1.61.0",
        "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
        "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.61.0-a010533", "6ecc9ea45be51d6040466072eeedef9a26dda15f",
        "a010533278912f092e6920447846f2c7b3402abe", "3cd446661d70a9f2bc5f9fcd58083efbd2f4b436",
        "1.61.0", "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
        "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.61.0-dc7d332", "113ea147d484da0c2eb3bd80e35fa934388b095e",
        "dc7d332bed63589982664eca493da925cd1da6ce", "75f5fd9ae7baa05ee775093661e258746a18b0fb",
        "1.61.0", "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
        "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.62.0-5a4fc2a", "e031be627ae35606770cee498f1101f050e75ef6",
        "5a4fc2a5a00f8523c231d840cbe9b2decb9b101e", "d51076f79dfac62020f83fa9430defe2ca605201",
        "1.62.0", "eefff9e671693d8eba2a1bb97a4f146923542ddf",
        "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.62.0-6de410c", "5e954b3e10e52a48024b6030d3125d35d4699fb3",
        "6de410cce1b7bb80a4195940092bd5e82d7c32cf", "c0d5374d8e0494df461f012458b937fae797d007",
        "1.62.0", "eefff9e671693d8eba2a1bb97a4f146923542ddf",
        "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.62.0-ba4862f", "7157ae8defde2e8698e5b6900bf4c6d9394b16d3",
        "ba4862f55813d34ab7ec6970507dc40e3ef8027f", "235168077df9621db3fcddfb677633bdcc946723",
        "1.62.0", "eefff9e671693d8eba2a1bb97a4f146923542ddf",
        "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.62.0-cebe07b", "6b5f8f663c08613d5c8c49308bc1d08326e02a8f",
        "cebe07b23d6ceabf286ad31a24ce1aed23321c29", "4ec6aad8d9d162ccc489fbf7a9ff4b37f3e83b95",
        "1.62.0", "eefff9e671693d8eba2a1bb97a4f146923542ddf",
        "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.62.0-d1ff64c", "ff0cd2c781a9689e26b0ba207e408649bf02fff1",
        "d1ff64c7f8938cb81b548bc7238c4cc9dc398a64", "feba9f46177dd802b698d5acd60896282b1508ff",
        "1.62.0", "eefff9e671693d8eba2a1bb97a4f146923542ddf",
        "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "dist/release/v1.62.0-d5bd522", "2abdc01c6a78b1a69eb7484dae151f646c603adc",
        "d5bd522bccc3d17498d3c0c1e437ca0909c975a4", "3de9d2ec9884d4c97c471ecbf32236572fb8d496",
        "1.62.0", "eefff9e671693d8eba2a1bb97a4f146923542ddf",
        "0d9912852060bae981c74dff56d24d1b12cdc5125a73b2c4c87d61bf51c787a4",
        "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
        "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
        "8cec307895b102363a85992f5f3f5a2c7b0d3730",
        "31f90404e5898913b14d61a470489ac307abfd6877e313d2d714e2204b3037f7",
    ),
    (
        "dist/release/v1.63.0-6167d6e", "041d65c0e5706b191eea172fbe59762f66cbf3c9",
        "6167d6ef82d1607ed65b7b795538eb4ccdb23cbe", "c3e961ac5cbef45d762962ecd50b4fafbdece958",
        "1.63.0", "036655ee0687f89a309b6ac18e763996e719695c",
        "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
        "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
        "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
        "91069155a2b5d14409d927af8708556f424740bd",
        "afd7f6338561ecd3597f32552e594f14630028f9ced64755f6dc11249b43d7a4",
    ),
    (
        "dist/release/v1.63.0-d1050f4", "d4a49d6be2e5bdccf6ceee3cc6f016524e4d02bc",
        "d1050f47598a1625205dc571313dc3d4d08cfcd3", "b18cee1e7f61d4873c0748bd48396d7aa9ccd985",
        "1.63.0", "036655ee0687f89a309b6ac18e763996e719695c",
        "c7d1e58bfcf635af6703dc519546b12ed7538a34ee298d493b3db373cb495c98",
        "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
        "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
        "cffb865aafcda0d20e66082f9c5eab4323f7b664",
        "d4fe097c6be47b5ca6198fbca412959c9777da2e6cafb863235be73c71a376a9",
    ),
    (
        "v1.62.0", "4913a778452003fcf8dc71a10222d5275ff28d5c",
        "77c4a15a7884080e48b095c8de2c384d01a87883", "1bf30a86c151890024040f0e4e1a533be17c5686",
        "1.62.0", "2d7f21a72798d4189f042e955e62ee799e90a90c",
        "75bef63d563a7e5062db6ad664ccb65a7581dbfd3d466655d1b3709bbad7ffa5",
        "35fa3d86020fe7b22768c199379508ddb4cef992",
        "4d7d0b4940afd1e0b0891801f75db2dce925ea6893cde82176aa0abe5b4c1872",
        "f76bf2a54600dd4ee8553664c9b9f36c4111e489",
        "f7073cf418c2ea7504f2bf1030d84d5a85be1b90f42f14895959e8318ff34e4e",
    ),
    (
        "v1.63.0", "eff2f060455f186fcd27f5e680825051baf037b7",
        "b5ee55366f3600b79748a9b56e063a9825172a45", "a418102a6d8254a14c81575d1d86aea7d28bd6f8",
        "1.63.0", "846e23a1dd09c7096784268b234fde7139915575",
        "2f13e9f4f765dbe18a68a6fbe4b58f211eccecd50deba60e45647fdef0b9f6cf",
        "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
        "caf6c54e8172ecc3d8f92a13fb6a739dddb8e9965e24bfa5a6e29d08f412aa5d",
        "cffb865aafcda0d20e66082f9c5eab4323f7b664",
        "d4fe097c6be47b5ca6198fbca412959c9777da2e6cafb863235be73c71a376a9",
    ),
)


def _missing_migrator_ledger() -> dict[str, dict[str, object]]:
    """Independent expected public seam for exact existing-input authorizations."""

    fields = (
        "tag",
        "tag_object",
        "commit",
        "tree",
        "version",
        "package_blob",
        "package_sha256",
        "policy_blob",
        "policy_sha256",
        "transition_blob",
        "transition_sha256",
    )
    return {
        values[0]: {
            "kind": "existing-inputs-missing-migrator",
            "role": "installed-source",
            **dict(zip(fields, values, strict=True)),
            "migrator_blob": None,
            "migrator_state": "absent",
            "overwrite_existing_inputs": False,
        }
        for values in _MISSING_MIGRATOR_FAILURES
    }


def _expected_pins() -> dict[str, dict[str, object]]:
    pins: dict[str, dict[str, object]] = {}
    for tag, identity in {
        **_PRE_V1201_MANIFESTLESS_MISSING_MIGRATOR,
        **_MANIFESTLESS_MISSING_MIGRATOR,
    }.items():
        pins[tag] = {
            "kind": "manifestless-missing-migrator",
            "role": "installed-source",
            "tag": tag,
            **identity,
            "manifest_blob": None,
            "policy_blob": None,
            "transition_blob": None,
            "migrator_blob": None,
            "unexpected_nonregular_paths": (),
        }
    shipped_symlink = {
        "path": ".pi/agent/extensions/dex",
        "blob": "f1c88c92cea996705f982e902bafb758156aef52",
        "target": "../../../pi-extensions/dex",
    }
    pins["v1.20.1"].update({"shipped_symlink": shipped_symlink})
    for tag in _PRE_V1201_SHIPPED_SYMLINK_TAGS:
        pins[tag].update({"shipped_symlink": shipped_symlink})
    pins["dist/release/v1.61.0-774437a"] = {
        "kind": "complete-manifest-retired-paths",
        "role": "installed-source",
        "tag": "dist/release/v1.61.0-774437a",
        "tag_object": "d1325426421fc0228865b2a64c8e780f2b8056ed",
        "commit": "774437aadfdb85bf834e2c2e1eacca6488364c18",
        "tree": "c3a71ece867e43c88dd30b8166c6087da2b344f2",
        "version": "1.61.0",
        "package_blob": "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
        "package_sha256": "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        "manifest_blob": "feef2bb3dd6756c7c54d76bdfd6128904c87f679",
        "manifest_sha256": "edf6e98bc16063c47b362280cfa33fd10f075a5d240d5884d5ded5d894cbcc63",
        "manifest_path_count": 768,
        "policy_blob": None,
        "transition_blob": None,
        "migrator_blob": None,
        "omission_identities": (
            "50a3e65dc2d65e6f6b28b30b630e06656d95ddd82f4a68a7152017119b110f90",
            "af78f3d480b78b5bb558d873b98638c91d532de98f84f8f50e73448a1404b37d",
        ),
        "unexpected_nonregular_paths": (),
    }
    pins["dist/release/v1.61.0-1ec1387"] = {
        "kind": "complete-manifest-retired-paths",
        "role": "installed-source",
        "tag": "dist/release/v1.61.0-1ec1387",
        "tag_object": "ce1b502ce499081fc0c006ae3cc195c172618e21",
        "commit": "1ec1387011b7ac1369d84271de26eb91c8a60141",
        "tree": "b63402413852cb3cedea8c83fd19d514e7d22916",
        "version": "1.61.0",
        "package_blob": "b5e268bfd8bfe62e3efbe5a141e8dbb020d73609",
        "package_sha256": "20d095aedcad0a13bd6b25ea183afcd5d367c438adb082b1044c582fb5c2ebf9",
        "manifest_blob": "b7e8e2dc52ea468330c3ba54c0e13441cb65d2e3",
        "manifest_sha256": "a8507dbb1fc836dd5882dd7b76ce7c137cef9999ab2e1f7c1b3c980539bced5b",
        "manifest_path_count": 765,
        "policy_blob": None,
        "transition_blob": None,
        "migrator_blob": None,
        "omission_identities": (),
        "unexpected_nonregular_paths": (),
    }
    pins["v1.62.0"] = {
        "kind": "self-omitting-manifest",
        "role": "installed-source",
        "tag": "v1.62.0",
        "tag_object": "4913a778452003fcf8dc71a10222d5275ff28d5c",
        "commit": "77c4a15a7884080e48b095c8de2c384d01a87883",
        "tree": "1bf30a86c151890024040f0e4e1a533be17c5686",
        "version": "1.62.0",
        "package_blob": "2d7f21a72798d4189f042e955e62ee799e90a90c",
        "package_sha256": "75bef63d563a7e5062db6ad664ccb65a7581dbfd3d466655d1b3709bbad7ffa5",
        "manifest_blob": "eb3ac8f377abc98199eaf49c02b638fce5aad69f",
        "manifest_sha256": "29dd6a9eccd8d358eda08506ac7d6b574cca78c1dec09c64ad24dd0ec359161d",
        "manifest_path_count": 987,
        "omitted_paths": ("System/.installed-files.manifest",),
        "policy_blob": None,
        "transition_blob": None,
        "migrator_blob": None,
        "unexpected_nonregular_paths": (),
    }
    pins["v1.75.0"] = {
        "kind": "incomplete-manifest",
        "role": "installed-source",
        "tag": "v1.75.0",
        "tag_object": None,
        "commit": "5e73481519ee9b5fe9a6c3196ee7cabaa0446ee8",
        "tree": "382b92df5b3a14da90e9122956353f589f2fc0b7",
        "package_blob": "1cacd5c174cfc309e855bd54ae96bcf04afa4079",
        "manifest_blob": "6d2105eb1e33bd007ef8b4e2e77b927508a150f7",
        "manifest_sha256": "6a065ef3bcce45ac8e42d8143a4eb9e3516ea633fd0cbe8c3d2aff10a137ec34",
        "manifest_path_count": 1201,
        "omitted_paths": _V175_OMISSIONS,
        "omitted_paths_sha256": "b476b6a35ac869339e93f6451f13f6a09c6622b7be6ba73ee6e82bc404cc567d",
        "policy_blob": "b2dfd209e83ecfed1d1f7fcc90be4e3444f08b2e",
        "transition_blob": "2a016eafa4f2712343c3eea206b5be22259e3362",
        "migrator_blob": "559a870762bd8feb68aac7b6a9f93ec2f99d1efd",
        "unexpected_nonregular_paths": (),
    }
    pins["v1.81.0"] = {
        "kind": "semantic-no-catalog",
        "role": "installed-source",
        "tag": "v1.81.0",
        "tag_object": None,
        "commit": "0f23787a22aa52afb40878df05e4819f77d179e6",
        "tree": "03e1832add6a27bc6c6dc833bfdba2b6cf7fd524",
        "package_blob": "f54091ab0c0d543c848bb1344b8a0048c067b89f",
        "catalog_blob": None,
        "manifest_blob": "1264aba3b8f1cff516caeb277380c09be1973e99",
        "manifest_sha256": "fdd28af603f7575efcfe358472a60d0513b08d2f0f7aecf8395f7a0da27ea8ca",
        "manifest_path_count": 1297,
        "policy_blob": "7d1f2b3ace56e12fce2ff01fafe6435cd1b59e59",
        "transition_blob": "4b7ad8ff59d95a5e0af7106cb40f3aafa699400c",
        "migrator_blob": "c73fe7e186abbcd8dc588fa5c94d6244bf156662",
        "unexpected_nonregular_paths": (),
    }
    for tag, identity in _NATIVE_MIGRATOR_TRANSPORT.items():
        pins[tag] = {
            "kind": "native-migrator-file-transport",
            "role": "installed-source",
            "tag": tag,
            **identity,
            **_COMMON_NATIVE_MIGRATOR,
            "unexpected_nonregular_paths": (),
        }
    return pins


def _ledger() -> dict[str, dict[str, object]]:
    """Normalize the bridge's read-only ledger without sharing test objects."""

    return {name: dict(pin) for name, pin in bridge.historic_compatibility_pins().items()}


def _authorize(evidence: dict[str, object]) -> str | None:
    return bridge.historic_compatibility_for(evidence)


def _missing_migrator_pins() -> dict[str, dict[str, object]]:
    return {
        name: dict(pin)
        for name, pin in bridge.historic_missing_migrator_pins().items()
    }


def _authorize_missing_migrator(evidence: dict[str, object]) -> str | None:
    return bridge.historic_missing_migrator_for(evidence)


def _git(repository: Path, *arguments: str) -> str:
    completed = subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "user.name=Dex Updater Test",
            "-c",
            "user.email=updater-test@example.com",
            "-C",
            str(repository),
            *arguments,
        ],
        check=True,
        capture_output=True,
    )
    return completed.stdout.decode("utf-8").strip()


def _historic_checkout(tmp_path: Path, pin: bridge.HistoricReleasePin) -> Path:
    """Make a disposable checkout backed by the test runner's real Git objects."""

    repository = tmp_path / "historic-vault"
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--no-checkout",
            str(Path(__file__).resolve().parents[2]),
            str(repository),
        ],
        check=True,
    )
    _git(repository, "checkout", "--quiet", "--detach", pin.commit)
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", pin.tag_object)
    return repository


def _restore_checkout(repository: Path, pin: bridge.HistoricReleasePin) -> None:
    _git(repository, "checkout", "--quiet", "--detach", "--force", pin.commit)
    _git(repository, "clean", "-dffx")
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", pin.tag_object)


def _delivery_adapter(
    tmp_path: Path,
    repository: Path,
) -> tuple[bridge._FoundationLifecycleService, object]:
    source = tmp_path / "foundation-source"
    migrator = source / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    migrator.parent.mkdir(parents=True)
    migrator.write_text("'use strict';\n", encoding="utf-8")

    engine = ModuleType("historic_delivery_engine")
    engine.TOPOLOGY_MIGRATOR_RELATIVE = bridge._TOPOLOGY_MIGRATOR_RELATIVE
    engine.topology_state = lambda _root: "invalid-combined"
    engine._migrator_command = lambda _root, _mode: []

    class DeliveryService:
        commit = ""

        def build_and_preview_delivered_release(self, _vault_root: Path, _release: object):
            entries = apply_update._tree_entries(repository, repository / ".git", self.commit)
            apply_update._verify_manifest(repository, repository / ".git", entries)
            for entry in entries:
                apply_update.portable_contract.resolve(entry.path)
            return entries

    service = DeliveryService()
    return bridge._FoundationLifecycleService(service, engine, apply_update, source), service


def _topology_command_adapter(
    tmp_path: Path,
) -> tuple[bridge._FoundationLifecycleService, ModuleType]:
    """Build the real bridge command adapter around a disposable migrator."""

    source = tmp_path / "foundation-topology-source"
    migrator = source / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    migrator.parent.mkdir(parents=True)
    migrator.write_text(
        """'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const policy = fs.readFileSync(
  path.join(process.cwd(), 'core/migrations/tracked-ignored-policy.yaml'),
  'utf8',
);
if (
  !/^schema_version:\\s*\\d+\\s*$/m.test(policy)
  || !/^active_baseline_version:\\s*\\d+\\s*$/m.test(policy)
) {
  throw new Error('Tracked-ignore policy is missing schema or active baseline.');
}
fs.readFileSync(path.join(process.cwd(), 'System/.local-only-preservation-transition.json'));
console.log(crypto.createHash('sha256').update(policy).digest('hex'));
""",
        encoding="utf-8",
    )

    engine = ModuleType("historic_topology_engine")
    engine.TOPOLOGY_MIGRATOR_RELATIVE = bridge._TOPOLOGY_MIGRATOR_RELATIVE
    engine.topology_state = lambda _root: "invalid-combined"

    def rejected_command(_root: Path, _mode: str) -> list[str]:
        raise RuntimeError("historic vault migrator was rejected")

    engine._migrator_command = rejected_command

    class TopologyService:
        pass

    return (
        bridge._FoundationLifecycleService(
            TopologyService(),
            engine,
            apply_update,
            source,
        ),
        engine,
    )


def _native_topology_command_adapter(
    tmp_path: Path,
) -> tuple[bridge._FoundationLifecycleService, ModuleType]:
    """Bind the bridge around the real native and fixed foundation migrators."""

    source = tmp_path / "foundation-native-source"
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--no-checkout",
            str(Path(__file__).resolve().parents[2]),
            str(source),
        ],
        check=True,
    )
    _git(source, "checkout", "--quiet", "--detach", bridge.FOUNDATION.commit)

    engine = ModuleType("native_topology_engine")
    engine.TOPOLOGY_MIGRATOR_RELATIVE = bridge._TOPOLOGY_MIGRATOR_RELATIVE
    engine.topology_state = lambda _root: "combined"

    def native_command(vault_root: Path, mode: str) -> list[str]:
        node = bridge._trusted_executable("node")
        assert node is not None
        return [
            str(node),
            str((Path(vault_root) / bridge._TOPOLOGY_MIGRATOR_RELATIVE).resolve()),
            mode,
        ]

    engine._migrator_command = native_command

    class TopologyService:
        pass

    return (
        bridge._FoundationLifecycleService(
            TopologyService(),
            engine,
            apply_update,
            source,
        ),
        engine,
    )


def _commit_nonregular_variant(repository: Path, base: str, mode: str, name: str) -> tuple[str, str]:
    _git(repository, "checkout", "--quiet", "--detach", "--force", base)
    if mode == "120000":
        target = repository / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to("CLAUDE.md")
        _git(repository, "add", "--", name)
    else:
        _git(repository, "update-index", "--add", "--cacheinfo", f"160000,{base},{name}")
    _git(repository, "commit", "--quiet", "-m", f"test {mode} entry")
    commit = _git(repository, "rev-parse", "HEAD^{commit}")
    return commit, _git(repository, "rev-parse", "HEAD^{tree}")


def _commit_manifestless_omission_variant(
    repository: Path,
    base: str,
    mutation: str,
) -> tuple[str, str]:
    """Create one real Git near-miss around the closed legacy omission pair."""

    readme = "extensions/tau-mirror/README-TAU-MIRROR.md"
    unexpected = "extensions/tau-mirror/unexpected.md"
    _git(repository, "checkout", "--quiet", "--detach", "--force", base)
    if mutation == "missing":
        _git(repository, "rm", "--quiet", "--", readme)
    elif mutation == "extra":
        blob = _git(repository, "rev-parse", f"{base}:{readme}")
        _git(
            repository,
            "update-index",
            "--add",
            "--cacheinfo",
            f"100644,{blob},{unexpected}",
        )
    elif mutation == "tampered-blob":
        (repository / readme).write_text("tampered historic bytes\n", encoding="utf-8")
        _git(repository, "add", "--", readme)
    elif mutation == "altered-mode":
        _git(repository, "update-index", "--chmod=+x", "--", readme)
    elif mutation == "renamed-path":
        _git(repository, "mv", "--", readme, unexpected)
    else:  # pragma: no cover - the parametrization below is deliberately closed
        raise AssertionError(f"unknown test mutation: {mutation}")
    _git(
        repository,
        "commit",
        "--quiet",
        "-m",
        f"test manifestless omission {mutation}",
    )
    commit = _git(repository, "rev-parse", "HEAD^{commit}")
    return commit, _git(repository, "rev-parse", "HEAD^{tree}")


def _commit_retired_manifest_variant(
    repository: Path,
    base: str,
    mutation: str,
    tracked_path: str = "extensions/tau-mirror/README-TAU-MIRROR.md",
) -> tuple[str, str, str, str]:
    """Create a manifest-consistent real Git near-miss around the retired pair."""

    unexpected = "extensions/tau-mirror/unexpected.md"
    manifest = repository / "System/.installed-files.manifest"
    _git(repository, "checkout", "--quiet", "--detach", "--force", base)
    (repository / unexpected).parent.mkdir(parents=True, exist_ok=True)
    paths = manifest.read_text(encoding="utf-8").splitlines()
    if mutation == "missing":
        _git(repository, "rm", "--quiet", "--", tracked_path)
        paths.remove(tracked_path)
    elif mutation == "extra":
        target = repository / unexpected
        target.write_text("unexpected retired content\n", encoding="utf-8")
        _git(repository, "add", "--", unexpected)
        paths.append(unexpected)
    elif mutation == "tampered-blob":
        (repository / tracked_path).write_text("tampered historic bytes\n", encoding="utf-8")
        _git(repository, "add", "--", tracked_path)
    elif mutation == "altered-mode":
        _git(repository, "update-index", "--chmod=+x", "--", tracked_path)
    elif mutation == "renamed-path":
        _git(repository, "mv", "--", tracked_path, unexpected)
        paths[paths.index(tracked_path)] = unexpected
    else:  # pragma: no cover - the parametrization below is deliberately closed
        raise AssertionError(f"unknown test mutation: {mutation}")
    if mutation in {"missing", "extra", "renamed-path"}:
        manifest.write_text("\n".join(sorted(paths)) + "\n", encoding="utf-8")
        _git(repository, "add", "--", "System/.installed-files.manifest")
    _git(repository, "commit", "--quiet", "-m", f"test retired manifest {mutation}")
    commit = _git(repository, "rev-parse", "HEAD^{commit}")
    tree = _git(repository, "rev-parse", "HEAD^{tree}")
    manifest_blob = _git(repository, "rev-parse", f"{commit}:System/.installed-files.manifest")
    manifest_sha256 = subprocess.run(
        ["git", "-C", str(repository), "cat-file", "blob", manifest_blob],
        check=True,
        capture_output=True,
    ).stdout
    return commit, tree, manifest_blob, hashlib.sha256(manifest_sha256).hexdigest()


def test_historic_ledger_is_exactly_the_closed_frozen_set() -> None:
    """No range, prefix, or latest-version fallback may enter this ledger."""

    assert _ledger() == _expected_pins()
    assert len(_MANIFESTLESS_MISSING_MIGRATOR) == 13
    assert len(_PRE_V1201_MANIFESTLESS_MISSING_MIGRATOR) == 4
    assert [pin.tag for pin in bridge.PRE_V1201_MANIFESTLESS_RELEASES] == [
        "v1.0.0",
        "v1.18.1",
        "dist/release/v1.18.1-db9382a",
        "v1.20.0",
    ]
    assert len(_V175_OMISSIONS) == 13
    assert len(_NATIVE_MIGRATOR_TRANSPORT) == 4


def test_missing_migrator_ledger_is_the_exact_13_case_failure_group() -> None:
    """The old existing-inputs problem cannot grow into a version-range rule."""

    assert _missing_migrator_pins() == _missing_migrator_ledger()
    assert len(_MISSING_MIGRATOR_FAILURES) == 13


@pytest.mark.parametrize("name", tuple(_missing_migrator_ledger()))
def test_each_missing_migrator_tuple_is_authorized_only_when_complete(name: str) -> None:
    evidence = deepcopy(_missing_migrator_ledger()[name])
    assert _authorize_missing_migrator(evidence) == name


@pytest.mark.parametrize("name", tuple(_missing_migrator_ledger()))
@pytest.mark.parametrize(
    "field",
    (
        "tag",
        "tag_object",
        "commit",
        "tree",
        "version",
        "package_blob",
        "package_sha256",
        "policy_blob",
        "policy_sha256",
        "transition_blob",
        "transition_sha256",
        "migrator_blob",
        "migrator_state",
        "overwrite_existing_inputs",
        "role",
    ),
)
def test_missing_migrator_one_field_near_miss_is_refused(
    name: str,
    field: str,
) -> None:
    evidence = deepcopy(_missing_migrator_ledger()[name])
    actual = evidence[field]
    if isinstance(actual, str):
        evidence[field] = ("0" * len(actual)) if actual else "changed"
    elif actual is None:
        evidence[field] = "unexpected-present-migrator"
    elif isinstance(actual, bool):
        evidence[field] = not actual
    else:  # pragma: no cover - fixed literal table guards the supported shapes.
        raise AssertionError(f"missing-migrator test has unsupported field: {field}")

    assert _authorize_missing_migrator(evidence) is None


def test_missing_migrator_tuple_cannot_borrow_a_nearby_release_inputs() -> None:
    source = deepcopy(_missing_migrator_ledger()["dist/release/v1.62.0-d5bd522"])
    nearby = _missing_migrator_ledger()["dist/release/v1.62.0-5a4fc2a"]
    source["policy_blob"] = nearby["policy_blob"]
    source["policy_sha256"] = nearby["policy_sha256"]
    source["transition_blob"] = nearby["transition_blob"]
    source["transition_sha256"] = nearby["transition_sha256"]

    assert _authorize_missing_migrator(source) is None


@pytest.mark.parametrize("name", tuple(_expected_pins()))
def test_each_frozen_historic_identity_authorizes_only_as_installed_source(name: str) -> None:
    evidence = deepcopy(_expected_pins()[name])

    assert _authorize(evidence) == name

    modern_target = deepcopy(evidence)
    modern_target["role"] = "delivery-target"
    assert _authorize(modern_target) is None


@pytest.mark.parametrize("name", tuple(_expected_pins()))
def test_one_tampered_identity_field_never_inherits_historic_authorization(name: str) -> None:
    evidence = deepcopy(_expected_pins()[name])
    evidence["package_blob"] = "0" * 40

    assert _authorize(evidence) is None


def test_cross_pairing_a_real_tree_and_a_real_package_is_not_compatibility() -> None:
    evidence = deepcopy(_expected_pins()["v1.57.0"])
    evidence["tree"] = _expected_pins()["v1.58.0"]["tree"]

    assert _authorize(evidence) is None


@pytest.mark.parametrize("name", _V161_RETIRED_MANIFEST_NAMES)
@pytest.mark.parametrize(
    "field",
    tuple(_expected_pins()["dist/release/v1.61.0-774437a"]),
)
def test_retired_manifest_one_field_near_miss_is_refused(
    name: str,
    field: str,
) -> None:
    evidence = deepcopy(_expected_pins()[name])
    actual = evidence[field]
    if isinstance(actual, str):
        evidence[field] = ("0" * len(actual)) if actual else "changed"
    elif actual is None:
        evidence[field] = "unexpected-present-input"
    elif isinstance(actual, int):
        evidence[field] = actual + 1
    elif isinstance(actual, tuple):
        evidence[field] = (("0" * 64), *actual[1:]) if actual else ("unexpected",)
    else:  # pragma: no cover - fixed literal table guards the supported shapes.
        raise AssertionError(f"retired-manifest test has unsupported field: {field}")

    assert _authorize(evidence) is None


def test_v120_tau_symlink_is_exact_and_another_symlink_is_not_allowed() -> None:
    evidence = deepcopy(_expected_pins()["v1.20.1"])
    assert _authorize(evidence) == "v1.20.1"

    evidence["shipped_symlink"] = {
        **evidence["shipped_symlink"],
        "target": "../../../../outside-the-vault",
    }
    assert _authorize(evidence) is None


def test_v120_manifestless_omission_identities_are_closed() -> None:
    evidence = deepcopy(_expected_pins()["v1.20.1"])
    assert _authorize(evidence) == "v1.20.1"

    exact = frozenset(
        {
            "af78f3d480b78b5bb558d873b98638c91d532de98f84f8f50e73448a1404b37d",
            "50a3e65dc2d65e6f6b28b30b630e06656d95ddd82f4a68a7152017119b110f90",
        }
    )
    assert bridge._manifestless_omission_identities_match(exact)

    omitted = next(iter(exact))
    tampered = frozenset((exact - {omitted}) | {"0" + omitted[1:]})
    assert not bridge._manifestless_omission_identities_match(tampered)
    assert not bridge._manifestless_omission_identities_match(exact - {omitted})
    assert not bridge._manifestless_omission_identities_match(exact | {"f" * 64})


@pytest.mark.parametrize("name", ("v1.75.0", "v1.81.0", "dist/release/v1.63.0-08ce719"))
def test_unexpected_nonregular_entry_is_not_hidden_by_a_known_historic_shape(name: str) -> None:
    evidence = deepcopy(_expected_pins()[name])
    evidence["unexpected_nonregular_paths"] = ("System/unsafe-link",)

    assert _authorize(evidence) is None


def test_missing_migrator_policy_transition_and_package_are_a_closed_tuple() -> None:
    evidence = deepcopy(_expected_pins()["v1.61.0"])
    assert _authorize(evidence) == "v1.61.0"

    # The empty historical tuple is not permission to borrow newer inputs.
    evidence["policy_blob"] = _COMMON_NATIVE_MIGRATOR["policy_blob"]
    evidence["transition_blob"] = _COMMON_NATIVE_MIGRATOR["transition_blob"]
    assert _authorize(evidence) is None


def test_native_file_transport_permission_is_not_reused_by_a_nearby_release() -> None:
    evidence = deepcopy(_expected_pins()["dist/release/v1.63.0-08ce719"])
    assert _authorize(evidence) == "dist/release/v1.63.0-08ce719"

    evidence["tag"] = "dist/release/v1.63.0-f2f288e"
    assert _authorize(evidence) is None


def test_modern_foundation_is_not_granted_any_historic_escape_hatch() -> None:
    """A current target is handled by normal validation, never this ledger."""

    assert _authorize(
        {
            "role": "delivery-target",
            "tag": bridge.FOUNDATION.tag,
            "tag_object": bridge.FOUNDATION.tag_object,
            "commit": bridge.FOUNDATION.commit,
            "tree": bridge.FOUNDATION.tree,
            "package_blob": "not-a-historic-package",
            "unexpected_nonregular_paths": (),
        }
    ) is None


def test_runtime_legacy_topology_matches_real_git_and_regular_files_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pin = bridge.MANIFESTLESS_SEMANTIC_RELEASES[1]
    nearby = bridge.MANIFESTLESS_SEMANTIC_RELEASES[2]
    repository = _historic_checkout(tmp_path, pin)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", (pin,))
    monkeypatch.setattr(bridge, "MISSING_MIGRATOR_RELEASES", ())

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True

    mutations = (
        replace(pin, tag_object=nearby.tag_object),
        replace(pin, tag_object_type="tag"),
        replace(pin, commit=nearby.commit),
        replace(pin, tree=nearby.tree),
        replace(pin, package_blob=nearby.package_blob),
        replace(pin, package_sha256="0" * 64),
    )
    for mutation in mutations:
        monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", (mutation,))
        assert bridge._supported_legacy_topology(repository, impossible_fallback) is False
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", (pin,))

    package = repository / bridge._PACKAGE_RELATIVE
    package.write_text('{"version":"1.49.0","tampered":true}\n', encoding="utf-8")
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    package.unlink()
    package.symlink_to("CLAUDE.md")
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    package.unlink()
    package.mkdir()
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", nearby.commit)
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _git(repository, "checkout", "--quiet", "--detach", "--force", bridge.FOUNDATION.commit)
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False


def test_runtime_legacy_topology_refuses_cross_borrowed_existing_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pin = bridge.MISSING_MIGRATOR_RELEASES[0]
    borrowed = bridge.MISSING_MIGRATOR_RELEASES[8]
    repository = _historic_checkout(tmp_path, pin.release)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", ())
    monkeypatch.setattr(bridge, "MISSING_MIGRATOR_RELEASES", (pin,))

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True

    for relative, blob in (
        (bridge._TRACKED_IGNORE_POLICY_RELATIVE, borrowed.inputs.policy_blob),
        (bridge._PRESERVATION_TRANSITION_RELATIVE, borrowed.inputs.transition_blob),
    ):
        (repository / relative).write_bytes(
            subprocess.run(
                ["git", "-C", str(repository), "cat-file", "blob", blob],
                check=True,
                capture_output=True,
            ).stdout
        )

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False


@pytest.mark.parametrize(
    "pin",
    (
        bridge.MISSING_MIGRATOR_RELEASES[2],
        bridge.MISSING_MIGRATOR_RELEASES[-2],
    ),
    ids=("dist-v1.61.0-dc7d332", "semantic-v1.62.0"),
)
def test_runtime_legacy_topology_accepts_an_exact_pin_after_its_label_is_pruned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pin: bridge.MissingMigratorPin,
) -> None:
    repository = _historic_checkout(tmp_path, pin.release)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", ())
    monkeypatch.setattr(bridge, "MISSING_MIGRATOR_RELEASES", (pin,))

    _git(repository, "update-ref", "-d", f"refs/tags/{pin.release.tag}")

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True


def test_runtime_legacy_topology_refuses_a_wrong_object_at_a_pruned_pin_label(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pin = bridge.MISSING_MIGRATOR_RELEASES[2]
    nearby = bridge.MISSING_MIGRATOR_RELEASES[1]
    repository = _historic_checkout(tmp_path, pin.release)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", ())
    monkeypatch.setattr(bridge, "MISSING_MIGRATOR_RELEASES", (pin,))

    _git(repository, "update-ref", f"refs/tags/{pin.release.tag}", nearby.release.commit)

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False


@pytest.mark.parametrize(
    "release_tag",
    (
        "dist/release/v1.61.0-dc7d332",
        "v1.62.0",
    ),
)
def test_runtime_schema_v1_policy_uses_read_only_foundation_compatibility(
    tmp_path: Path,
    release_tag: str,
) -> None:
    pin = next(pin for pin in bridge.MISSING_MIGRATOR_RELEASES if pin.release.tag == release_tag)
    repository = _historic_checkout(tmp_path, pin.release)
    adapter, engine = _topology_command_adapter(tmp_path)
    policy_path = repository / bridge._TRACKED_IGNORE_POLICY_RELATIVE
    transition_path = repository / bridge._PRESERVATION_TRANSITION_RELATIVE
    original_policy = policy_path.read_bytes()
    original_transition = transition_path.read_bytes()

    with adapter._topology_source():
        assert engine.topology_state(repository) == "combined"
        command = engine._migrator_command(repository, "--dry-run")

    assert command[-2:] == [str(adapter._migrator), "--dry-run"]
    completed = subprocess.run(
        command,
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == bridge._LEGACY_TRACKED_IGNORE_POLICY_SHA256
    assert policy_path.read_bytes() == original_policy
    assert transition_path.read_bytes() == original_transition


def test_runtime_schema_v2_policy_remains_the_exact_existing_input(
    tmp_path: Path,
) -> None:
    pin = next(
        pin
        for pin in bridge.MISSING_MIGRATOR_RELEASES
        if pin.release.tag == "dist/release/v1.62.0-d5bd522"
    )
    repository = _historic_checkout(tmp_path, pin.release)
    adapter, engine = _topology_command_adapter(tmp_path)

    with adapter._topology_source():
        assert engine.topology_state(repository) == "combined"
        command = engine._migrator_command(repository, "--dry-run")

    completed = subprocess.run(
        command,
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == pin.inputs.policy_sha256


@pytest.mark.parametrize("release_tag", tuple(_NATIVE_MIGRATOR_TRANSPORT))
def test_native_transport_preserves_the_exact_customer_profile_bytes(
    tmp_path: Path,
    release_tag: str,
) -> None:
    pin = next(
        pin
        for pin in bridge.NATIVE_MIGRATOR_TRANSPORT_RELEASES
        if pin.tag == release_tag
    )
    repository = _historic_checkout(tmp_path, pin)
    _git(repository, "update-ref", "refs/heads/release", bridge.FOUNDATION.commit)
    adapter, engine = _native_topology_command_adapter(tmp_path)
    profile = repository / "System" / "user-profile.yaml"
    original_profile = profile.read_bytes()
    original_sha256 = hashlib.sha256(original_profile).hexdigest()

    with adapter._topology_source():
        assert engine.topology_state(repository) == "combined"
        command = engine._migrator_command(repository, "--auto")

    completed = subprocess.run(
        command,
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )

    assert completed.returncode == 0, completed.stderr
    assert profile.read_bytes() == original_profile
    assert hashlib.sha256(profile.read_bytes()).hexdigest() == original_sha256


@pytest.mark.parametrize("mode", ("--dry-run", "--auto"))
def test_runtime_legacy_command_refuses_exact_cross_borrow_after_authorization(
    tmp_path: Path,
    mode: str,
) -> None:
    pin = bridge.MISSING_MIGRATOR_RELEASES[3]
    borrowed = bridge.MISSING_MIGRATOR_RELEASES[8]
    assert pin.release.version == borrowed.release.version
    assert pin.release.package_blob == borrowed.release.package_blob
    assert pin.inputs != borrowed.inputs

    repository = _historic_checkout(tmp_path, pin.release)
    adapter, engine = _topology_command_adapter(tmp_path)

    with adapter._topology_source():
        assert engine.topology_state(repository) == "combined"
        for relative, blob in (
            (bridge._TRACKED_IGNORE_POLICY_RELATIVE, borrowed.inputs.policy_blob),
            (bridge._PRESERVATION_TRANSITION_RELATIVE, borrowed.inputs.transition_blob),
        ):
            (repository / relative).write_bytes(
                subprocess.run(
                    ["git", "-C", str(repository), "cat-file", "blob", blob],
                    check=True,
                    capture_output=True,
                ).stdout
            )

        with pytest.raises(bridge.BridgeError, match="identity changed after authorization"):
            engine._migrator_command(repository, mode)


def test_runtime_legacy_command_refuses_existing_inputs_added_to_absent_class(
    tmp_path: Path,
) -> None:
    pin = bridge.MANIFESTLESS_SEMANTIC_RELEASES[1]
    borrowed = bridge.MISSING_MIGRATOR_RELEASES[8]
    repository = _historic_checkout(tmp_path, pin)
    adapter, engine = _topology_command_adapter(tmp_path)

    with adapter._topology_source():
        assert engine.topology_state(repository) == "combined"
        for relative, blob in (
            (bridge._TRACKED_IGNORE_POLICY_RELATIVE, borrowed.inputs.policy_blob),
            (bridge._PRESERVATION_TRANSITION_RELATIVE, borrowed.inputs.transition_blob),
        ):
            candidate = repository / relative
            candidate.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_bytes(
                subprocess.run(
                    ["git", "-C", str(repository), "cat-file", "blob", blob],
                    check=True,
                    capture_output=True,
                ).stdout
            )

        with pytest.raises(bridge.BridgeError, match="identity changed after authorization"):
            engine._migrator_command(repository, "--dry-run")


def test_bound_legacy_preload_refuses_cross_borrow_after_command_creation(
    tmp_path: Path,
) -> None:
    pin = bridge.MISSING_MIGRATOR_RELEASES[3]
    borrowed = bridge.MISSING_MIGRATOR_RELEASES[8]
    repository = _historic_checkout(tmp_path, pin.release)
    adapter, engine = _topology_command_adapter(tmp_path)

    with adapter._topology_source():
        assert engine.topology_state(repository) == "combined"
        command = engine._migrator_command(repository, "--dry-run")

    for relative, blob in (
        (bridge._TRACKED_IGNORE_POLICY_RELATIVE, borrowed.inputs.policy_blob),
        (bridge._PRESERVATION_TRANSITION_RELATIVE, borrowed.inputs.transition_blob),
    ):
        (repository / relative).write_bytes(
            subprocess.run(
                ["git", "-C", str(repository), "cat-file", "blob", blob],
                check=True,
                capture_output=True,
            ).stdout
        )

    completed = subprocess.run(
        command,
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        env=bridge._bridge_environment(),
    )
    assert completed.returncode != 0
    assert "refused an unknown legacy compatibility tuple" in completed.stderr


@pytest.mark.parametrize("pin_attribute", _V161_RETIRED_MANIFEST_PIN_ATTRIBUTES)
def test_runtime_retired_manifest_topology_requires_exact_git_and_absent_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pin_attribute: str,
) -> None:
    pin = getattr(bridge, pin_attribute)
    nearby = bridge.MANIFESTLESS_SEMANTIC_RELEASES[-1]
    repository = _historic_checkout(tmp_path, pin)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", ())
    monkeypatch.setattr(bridge, "MISSING_MIGRATOR_RELEASES", ())

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True

    mutations = (
        replace(pin, tag_object=nearby.tag_object),
        replace(pin, tag_object_type="commit"),
        replace(pin, commit=nearby.commit),
        replace(pin, tree=nearby.tree),
        replace(pin, package_blob=nearby.package_blob),
        replace(pin, package_sha256="0" * 64),
    )
    for mutation in mutations:
        monkeypatch.setattr(bridge, pin_attribute, mutation)
        assert bridge._supported_legacy_topology(repository, impossible_fallback) is False
    monkeypatch.setattr(bridge, pin_attribute, pin)

    package = repository / bridge._PACKAGE_RELATIVE
    package.write_text('{"version":"1.61.0","tampered":true}\n', encoding="utf-8")
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    package.unlink()
    package.symlink_to("CLAUDE.md")
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    package.unlink()
    package.mkdir()
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)

    absent_inputs = (
        bridge._TRACKED_IGNORE_POLICY_RELATIVE,
        bridge._PRESERVATION_TRANSITION_RELATIVE,
        bridge._TOPOLOGY_MIGRATOR_RELATIVE,
    )
    for relative in absent_inputs:
        candidate = repository / relative
        candidate.parent.mkdir(parents=True, exist_ok=True)
        candidate.write_text("unexpected compatibility input\n", encoding="utf-8")
        assert bridge._supported_legacy_topology(repository, impossible_fallback) is False
        candidate.unlink()

    symlink = repository / bridge._TRACKED_IGNORE_POLICY_RELATIVE
    symlink.symlink_to(repository / "CLAUDE.md")
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", nearby.commit)
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False

    _restore_checkout(repository, pin)
    _git(repository, "checkout", "--quiet", "--detach", "--force", bridge.FOUNDATION.commit)
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False


def test_runtime_native_transport_matches_only_exact_git_and_regular_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pin = bridge.NATIVE_MIGRATOR_TRANSPORT_RELEASES[0]
    nearby = bridge.NATIVE_MIGRATOR_TRANSPORT_RELEASES[1]
    repository = _historic_checkout(tmp_path, pin)

    assert bridge._native_transport_release(repository) == pin
    monkeypatch.setattr(bridge, "NATIVE_MIGRATOR_TRANSPORT_RELEASES", (pin,))

    package = repository / bridge._PACKAGE_RELATIVE
    package.write_text('{"version":"1.63.0","tampered":true}\n', encoding="utf-8")
    assert bridge._native_transport_release(repository) is None

    _restore_checkout(repository, pin)
    candidate = repository / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    candidate.unlink()
    candidate.symlink_to(repository / "CLAUDE.md")
    assert bridge._native_transport_release(repository) is None

    _restore_checkout(repository, pin)
    candidate = repository / bridge._TRACKED_IGNORE_POLICY_RELATIVE
    candidate.unlink()
    candidate.mkdir()
    assert bridge._native_transport_release(repository) is None

    _restore_checkout(repository, pin)
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", nearby.tag_object)
    assert bridge._native_transport_release(repository) is None

    _git(repository, "checkout", "--quiet", "--detach", "--force", bridge.FOUNDATION.commit)
    assert bridge._native_transport_release(repository) is None


def test_runtime_manifest_omission_adapter_accepts_only_exact_historic_trees(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifestless = bridge.MANIFESTLESS_SEMANTIC_RELEASES[0]
    repository = _historic_checkout(tmp_path, manifestless)
    adapter, service = _delivery_adapter(tmp_path, repository)

    service.commit = manifestless.commit
    _git(repository, "update-ref", "refs/dex/installed", manifestless.commit)
    entries = adapter.build_and_preview_delivered_release(repository, {})
    assert bridge._LEGACY_SHIPPED_SYMLINK_RELATIVE.as_posix() not in {
        entry.path for entry in entries
    }
    assert "System/.installed-files.manifest" not in {entry.path for entry in entries}

    defective = bridge.V175_DEFECTIVE_MANIFEST_RELEASE
    _restore_checkout(repository, defective)
    service.commit = defective.commit
    _git(repository, "update-ref", "refs/dex/installed", defective.commit)
    entries = adapter.build_and_preview_delivered_release(repository, {})
    paths = {entry.path for entry in entries}
    assert len(entries) == 1201
    assert paths.isdisjoint(bridge._V175_DEFECTIVE_MANIFEST_OMISSIONS)

    changed = dict(bridge._V175_DEFECTIVE_MANIFEST_OMISSIONS)
    changed[next(iter(changed))] = "0" * 40
    monkeypatch.setattr(bridge, "_V175_DEFECTIVE_MANIFEST_OMISSIONS", changed)
    with pytest.raises(apply_update.ReleaseVerificationError, match="omission changed"):
        adapter.build_and_preview_delivered_release(repository, {})


def test_runtime_self_omitting_manifest_adapter_accepts_exact_semantic_v162_tree(
    tmp_path: Path,
) -> None:
    pin = bridge.V162_SELF_OMITTING_MANIFEST_RELEASE
    repository = _historic_checkout(tmp_path, pin)
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = pin.commit
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)

    entries = adapter.build_and_preview_delivered_release(repository, {})

    assert len(entries) == 988
    assert "System/.installed-files.manifest" in {entry.path for entry in entries}


def test_runtime_self_omitting_manifest_adapter_refuses_an_extra_omission(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pin = bridge.V162_SELF_OMITTING_MANIFEST_RELEASE
    repository = _historic_checkout(tmp_path, pin)
    manifest = repository / "System/.installed-files.manifest"
    paths = manifest.read_text(encoding="utf-8").splitlines()
    paths.remove("CLAUDE.md")
    manifest.write_text("\n".join(paths) + "\n", encoding="utf-8")
    _git(repository, "add", "--", "System/.installed-files.manifest")
    _git(repository, "commit", "--quiet", "-m", "test extra manifest omission")
    commit = _git(repository, "rev-parse", "HEAD^{commit}")
    tree = _git(repository, "rev-parse", "HEAD^{tree}")
    manifest_blob = _git(
        repository,
        "rev-parse",
        "HEAD:System/.installed-files.manifest",
    )
    manifest_bytes = manifest.read_bytes()
    mutated_pin = replace(
        pin,
        tag_object=commit,
        tag_object_type="commit",
        commit=commit,
        tree=tree,
    )
    monkeypatch.setattr(bridge, "V162_SELF_OMITTING_MANIFEST_RELEASE", mutated_pin)
    monkeypatch.setattr(bridge, "_V162_SELF_OMITTING_MANIFEST_BLOB", manifest_blob)
    monkeypatch.setattr(
        bridge,
        "_V162_SELF_OMITTING_MANIFEST_SHA256",
        hashlib.sha256(manifest_bytes).hexdigest(),
    )
    monkeypatch.setattr(
        bridge,
        "_V162_SELF_OMITTING_MANIFEST_PATH_COUNT",
        len(paths),
    )
    _git(repository, "update-ref", "refs/dex/installed", commit)
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = commit

    with pytest.raises(
        apply_update.ReleaseVerificationError,
        match="self-omitting manifest identity changed",
    ):
        adapter.build_and_preview_delivered_release(repository, {})


def test_runtime_retired_manifest_adapter_accepts_exact_public_git_tree(
    tmp_path: Path,
) -> None:
    pin = _V161_RETIRED_MANIFEST_RELEASE
    repository = _historic_checkout(tmp_path, pin)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True

    # The split migration moves the original Git store into the pre-split
    # archive, then brain.git fetches the installed commit with --no-tags.
    # Delivery must rely on the already-proven installed identity, not expect
    # the annotated release tag to be present in the new brain store.
    _git(repository, "update-ref", "-d", f"refs/tags/{pin.tag}")
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = pin.commit
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)
    retired_bytes = {
        relative: (repository / relative).read_bytes()
        for relative in (
            "extensions/tau-mirror/README-TAU-MIRROR.md",
            "extensions/tau-mirror/tau-mirror-integration.ts",
        )
    }

    entries = adapter.build_and_preview_delivered_release(repository, {})

    assert bridge.V161_RETIRED_MANIFEST_RELEASE == pin
    assert bridge._V161_RETIRED_MANIFEST_BLOB == "feef2bb3dd6756c7c54d76bdfd6128904c87f679"
    assert (
        bridge._V161_RETIRED_MANIFEST_SHA256
        == "edf6e98bc16063c47b362280cfa33fd10f075a5d240d5884d5ded5d894cbcc63"
    )
    assert len(entries) == 766
    assert {
        "extensions/tau-mirror/README-TAU-MIRROR.md",
        "extensions/tau-mirror/tau-mirror-integration.ts",
    }.isdisjoint(entry.path for entry in entries)
    assert {
        relative: (repository / relative).read_bytes() for relative in retired_bytes
    } == retired_bytes


def test_runtime_early_retired_manifest_adapter_accepts_exact_public_git_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real early v1.61 archive needs its own complete-manifest proof."""

    pin = bridge.V161_EARLY_RETIRED_MANIFEST_RELEASE
    repository = _historic_checkout(tmp_path, pin)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True

    # This must remain a closed identity match, not a broad v1.61 exception.
    monkeypatch.setattr(
        bridge,
        "V161_EARLY_RETIRED_MANIFEST_RELEASE",
        replace(pin, tree="0" * 40),
    )
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False
    monkeypatch.setattr(bridge, "V161_EARLY_RETIRED_MANIFEST_RELEASE", pin)

    _git(repository, "update-ref", "-d", f"refs/tags/{pin.tag}")
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = pin.commit
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)

    entries = adapter.build_and_preview_delivered_release(repository, {})

    assert bridge.V161_EARLY_RETIRED_MANIFEST_RELEASE == pin
    assert len(entries) == 765


@pytest.mark.parametrize(
    ("pin_attribute", "tracked_path"),
    (
        (
            "V161_RETIRED_MANIFEST_RELEASE",
            "extensions/tau-mirror/README-TAU-MIRROR.md",
        ),
        ("V161_EARLY_RETIRED_MANIFEST_RELEASE", "CLAUDE.md"),
    ),
)
@pytest.mark.parametrize(
    "mutation",
    ("missing", "extra", "tampered-blob", "altered-mode", "renamed-path"),
)
def test_runtime_retired_manifest_adapter_binds_real_git_near_misses_to_installed_commit(
    tmp_path: Path,
    pin_attribute: str,
    tracked_path: str,
    mutation: str,
) -> None:
    pin = getattr(bridge, pin_attribute)
    repository = _historic_checkout(tmp_path, pin)
    commit, _tree, _manifest_blob, _manifest_sha256 = _commit_retired_manifest_variant(
        repository,
        pin.commit,
        mutation,
        tracked_path,
    )
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = pin.commit
    _git(repository, "update-ref", "refs/dex/installed", commit)

    with pytest.raises(
        apply_update.ReleaseVerificationError,
        match="historic retired-manifest identity changed",
    ):
        adapter.build_and_preview_delivered_release(repository, {})


@pytest.mark.parametrize(
    ("mutation", "message"),
    (
        ("missing", "omission set changed"),
        ("extra", "unknown unclassified path"),
        ("tampered-blob", "unknown unclassified path"),
        ("altered-mode", "unknown unclassified path"),
        ("renamed-path", "unknown unclassified path"),
    ),
)
def test_runtime_retired_manifest_adapter_refuses_real_git_identity_near_misses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
    message: str,
) -> None:
    pin = _V161_RETIRED_MANIFEST_RELEASE
    repository = _historic_checkout(tmp_path, pin)
    commit, tree, manifest_blob, manifest_sha256 = _commit_retired_manifest_variant(
        repository,
        pin.commit,
        mutation,
    )
    mutated_pin = replace(
        pin,
        tag_object=commit,
        tag_object_type="commit",
        commit=commit,
        tree=tree,
    )
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", commit)
    _git(repository, "update-ref", "refs/dex/installed", commit)
    monkeypatch.setattr(bridge, "V161_RETIRED_MANIFEST_RELEASE", mutated_pin, raising=False)
    monkeypatch.setattr(bridge, "_V161_RETIRED_MANIFEST_BLOB", manifest_blob, raising=False)
    monkeypatch.setattr(
        bridge,
        "_V161_RETIRED_MANIFEST_SHA256",
        manifest_sha256,
        raising=False,
    )
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = commit

    with pytest.raises(apply_update.ReleaseVerificationError, match=message):
        adapter.build_and_preview_delivered_release(repository, {})


@pytest.mark.parametrize(
    ("mutation", "message"),
    (
        ("missing", "omission set changed"),
        ("extra", "unknown unclassified path"),
        ("tampered-blob", "unknown unclassified path"),
        ("altered-mode", "unknown unclassified path"),
        ("renamed-path", "unknown unclassified path"),
    ),
)
def test_runtime_manifest_omission_adapter_refuses_real_git_identity_near_misses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
    message: str,
) -> None:
    pin = bridge.MANIFESTLESS_SEMANTIC_RELEASES[1]
    repository = _historic_checkout(tmp_path, pin)
    commit, tree = _commit_manifestless_omission_variant(
        repository,
        pin.commit,
        mutation,
    )
    # Rebind only the immutable outer tree pin so this near-miss reaches the
    # production omission matcher; neither its identity function nor its
    # closed expected set is replaced here.
    mutated_pin = replace(pin, commit=commit, tree=tree)
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", (mutated_pin,))
    _git(repository, "update-ref", "refs/dex/installed", commit)
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = commit

    with pytest.raises(apply_update.ReleaseVerificationError, match=message):
        adapter.build_and_preview_delivered_release(repository, {})


@pytest.mark.parametrize(
    ("mode", "message"),
    (("120000", "unknown symlink"), ("160000", "ambiguous")),
)
def test_runtime_manifest_omission_adapter_refuses_real_unknown_nonregular_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    message: str,
) -> None:
    defective = bridge.V175_DEFECTIVE_MANIFEST_RELEASE
    repository = _historic_checkout(tmp_path, defective)
    commit, tree = _commit_nonregular_variant(
        repository,
        defective.commit,
        mode,
        "System/unexpected-nonregular",
    )
    mutation = replace(
        defective,
        tag_object=commit,
        tag_object_type="commit",
        commit=commit,
        tree=tree,
    )
    monkeypatch.setattr(bridge, "V175_DEFECTIVE_MANIFEST_RELEASE", mutation)
    _git(repository, "update-ref", "refs/dex/installed", commit)
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = commit

    with pytest.raises(apply_update.ReleaseVerificationError, match=message):
        adapter.build_and_preview_delivered_release(repository, {})


def test_runtime_manifest_adapter_binds_entries_to_installed_commit_and_keeps_unknown_modern_strict(
    tmp_path: Path,
) -> None:
    pin = bridge.MANIFESTLESS_SEMANTIC_RELEASES[1]
    nearby = bridge.MANIFESTLESS_SEMANTIC_RELEASES[2]
    repository = _historic_checkout(tmp_path, pin)
    adapter, _service = _delivery_adapter(tmp_path, repository)
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)

    with adapter._legacy_delivery_source():
        entries = apply_update._tree_entries(repository, repository / ".git", pin.commit)
        _git(repository, "update-ref", "refs/dex/installed", nearby.commit)
        with pytest.raises(apply_update.ReleaseVerificationError, match="identity changed"):
            apply_update._verify_manifest(repository, repository / ".git", entries)

    modern = bridge.V181_UNBOUND_JOURNEY_SOURCE.release
    _restore_checkout(repository, modern)
    _git(repository, "rm", "--quiet", "System/.installed-files.manifest")
    _git(repository, "commit", "--quiet", "-m", "test unknown manifestless modern tree")
    unknown_commit = _git(repository, "rev-parse", "HEAD^{commit}")
    _git(repository, "update-ref", "refs/dex/installed", unknown_commit)
    with adapter._legacy_delivery_source():
        entries = apply_update._tree_entries(repository, repository / ".git", unknown_commit)
        with pytest.raises(apply_update.ReleaseVerificationError, match="missing its installed-files manifest"):
            apply_update._verify_manifest(repository, repository / ".git", entries)


def test_exact_unbound_journey_source_uses_real_git_identity_and_artifact_blobs(
    tmp_path: Path,
) -> None:
    pin = bridge.V181_UNBOUND_JOURNEY_SOURCE
    repository = _historic_checkout(tmp_path, pin.release)

    assert bridge.exact_unbound_journey_source(repository, pin.release.tag) == pin.release.commit

    nearby = bridge.MANIFESTLESS_SEMANTIC_RELEASES[-1]
    release_mutations = (
        replace(pin.release, tag_object=nearby.tag_object),
        replace(pin.release, commit=nearby.commit),
        replace(pin.release, tree=nearby.tree),
    )
    for release in release_mutations:
        assert bridge.exact_unbound_journey_source(
            repository,
            pin.release.tag,
            replace(pin, release=release),
        ) is None

    first_artifact = pin.artifacts[0]
    changed_artifacts = ((first_artifact[0], "0" * 40, first_artifact[2]), *pin.artifacts[1:])
    assert bridge.exact_unbound_journey_source(
        repository,
        pin.release.tag,
        replace(pin, artifacts=changed_artifacts),
    ) is None

    _git(repository, "update-ref", f"refs/tags/{pin.release.tag}", nearby.commit)
    assert bridge.exact_unbound_journey_source(repository, pin.release.tag) is None
    assert bridge.exact_unbound_journey_source(repository, bridge.FOUNDATION.tag) is None

    _restore_checkout(repository, pin.release)
    catalog = repository / "System/.release-catalog.json"
    catalog.write_text("{}\n", encoding="utf-8")
    _git(repository, "add", "--", catalog.relative_to(repository).as_posix())
    _git(repository, "commit", "--quiet", "-m", "test catalog-bearing source")
    catalog_commit = _git(repository, "rev-parse", "HEAD^{commit}")
    catalog_tree = _git(repository, "rev-parse", "HEAD^{tree}")
    _git(repository, "update-ref", f"refs/tags/{pin.release.tag}", catalog_commit)
    catalog_pin = replace(
        pin,
        release=replace(
            pin.release,
            tag_object=catalog_commit,
            commit=catalog_commit,
            tree=catalog_tree,
        ),
    )
    assert bridge.exact_unbound_journey_source(repository, pin.release.tag, catalog_pin) is None


_V1181_USER_FILES = {
    "00-Inbox/Meetings/2026-01-15 - Customer Call.md": (
        b"# Customer Call\nprivate meeting notes\n"
    ),
    "03-Tasks/Tasks.md": b"- [ ] Keep the private task ^task-20260115-001\n",
    "03-Tasks/Private_Followups.md": b"- [ ] A task that only exists in this vault\n",
    ".claude/skills-custom/keep-this-skill/SKILL.md": (
        b"# Keep this skill\nuser-owned custom skill\n"
    ),
    ".claude/skills/keep-this-skill/SKILL.md": (
        b"# Keep this skill\nuser-owned live custom skill\n"
    ),
}
# Historic 1.18.1 still tracked a seed Tasks.md. Personal files added later
# must stay off the write set; the seed path is asserted on disk instead.
_V1181_USER_ONLY_PATHS = frozenset(_V1181_USER_FILES) - {"03-Tasks/Tasks.md"}


def _write_v1181_user_files(repository: Path) -> dict[str, bytes]:
    payload = dict(_V1181_USER_FILES)
    claude = repository / "CLAUDE.md"
    payload["CLAUDE.md"] = claude.read_bytes() + (
        b"\n## USER_EXTENSIONS_START\n"
        b"Do not overwrite my custom instruction.\n"
        b"## USER_EXTENSIONS_END\n"
    )
    for relative, content in payload.items():
        path = repository / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return payload


def _assert_user_files_unchanged(repository: Path, payload: dict[str, bytes]) -> None:
    for relative, content in payload.items():
        assert (repository / relative).read_bytes() == content


def test_pre_v1201_pins_authorize_their_real_git_trees(tmp_path: Path) -> None:
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    for pin in bridge.PRE_V1201_MANIFESTLESS_RELEASES:
        repository = _historic_checkout(tmp_path / pin.commit, pin)
        authorization = bridge._legacy_topology_authorization(
            repository, impossible_fallback
        )
        assert authorization is not None
        assert authorization.release == pin
        assert authorization.kind == "absent-inputs"


def test_v1181_combined_vault_bridges_and_preserves_user_files(tmp_path: Path) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    repository = _historic_checkout(tmp_path, pin)
    payload = _write_v1181_user_files(repository)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )

    authorization = bridge._legacy_topology_authorization(
        repository, impossible_fallback
    )
    assert authorization is not None
    assert authorization.release.tag == "v1.18.1"
    assert authorization.release.commit == pin.commit
    _assert_user_files_unchanged(repository, payload)

    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = pin.commit
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)
    entries = adapter.build_and_preview_delivered_release(repository, {})
    write_paths = {entry.path for entry in entries}
    assert write_paths.isdisjoint(_V1181_USER_ONLY_PATHS)
    _assert_user_files_unchanged(repository, payload)


def test_v1181_still_matches_after_later_same_package_commits_and_a_retargeted_tag(
    tmp_path: Path,
) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    nearby = bridge.PRE_V1201_MANIFESTLESS_RELEASES[2]
    repository = _historic_checkout(tmp_path, pin)
    payload = _write_v1181_user_files(repository)
    tracked = repository / "README.md"
    tracked.write_bytes(tracked.read_bytes() + b"\nlocal vault note\n")
    _git(repository, "add", "--", "README.md")
    _git(repository, "commit", "--quiet", "-m", "user notes on a 1.18.1 vault")
    head = _git(repository, "rev-parse", "HEAD^{commit}")
    _git(repository, "update-ref", f"refs/tags/{pin.tag}", head)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )

    assert bridge._matches_historic_release(repository, pin) is False
    assert bridge._matches_historic_package_origin(repository, pin) is True
    assert bridge._matches_historic_package_origin(repository, nearby) is False
    authorization = bridge._legacy_topology_authorization(
        repository, impossible_fallback
    )
    assert authorization is not None
    assert authorization.release == pin
    _assert_user_files_unchanged(repository, payload)


def test_v1181_pin_mutations_and_unknown_combined_layouts_are_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    nearby = bridge.PRE_V1201_MANIFESTLESS_RELEASES[2]
    repository = _historic_checkout(tmp_path, pin)
    payload = _write_v1181_user_files(repository)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    monkeypatch.setattr(bridge, "MANIFESTLESS_SEMANTIC_RELEASES", ())
    monkeypatch.setattr(bridge, "MISSING_MIGRATOR_RELEASES", ())
    monkeypatch.setattr(bridge, "PRE_V1201_MANIFESTLESS_RELEASES", (pin,))

    assert bridge._supported_legacy_topology(repository, impossible_fallback) is True

    mutations = (
        replace(pin, commit=nearby.commit),
        replace(pin, tree=nearby.tree),
    )
    for mutation in mutations:
        monkeypatch.setattr(bridge, "PRE_V1201_MANIFESTLESS_RELEASES", (mutation,))
        assert bridge._supported_legacy_topology(repository, impossible_fallback) is False
    monkeypatch.setattr(bridge, "PRE_V1201_MANIFESTLESS_RELEASES", (pin,))

    package = repository / bridge._PACKAGE_RELATIVE
    original_package = package.read_bytes()
    package.write_text('{"name":"dex-pkm","version":"9.9.9"}\n', encoding="utf-8")
    assert bridge._supported_legacy_topology(repository, impossible_fallback) is False
    package.write_bytes(original_package)
    _assert_user_files_unchanged(repository, payload)

    unknown = tmp_path / "unknown-combined"
    subprocess.run(["git", "init", "--quiet", str(unknown)], check=True)
    (unknown / "package.json").write_text(
        '{"name":"dex-pkm","version":"1.19.99"}\n',
        encoding="utf-8",
    )
    _git(unknown, "add", "--", "package.json")
    _git(unknown, "commit", "--quiet", "-m", "unknown combined layout")
    notes = unknown / "00-Inbox" / "private.md"
    notes.parent.mkdir(parents=True)
    notes.write_bytes(b"leave this note alone\n")
    monkeypatch.setattr(bridge, "PRE_V1201_MANIFESTLESS_RELEASES", ())
    assert bridge._legacy_topology_authorization(unknown, impossible_fallback) is None
    assert (
        "not one of the historic layouts this bridge knows how to start from"
        in bridge._topology_refusal_detail(unknown, "invalid-combined")
    )
    assert notes.read_bytes() == b"leave this note alone\n"
    _assert_user_files_unchanged(repository, payload)


@pytest.mark.parametrize(
    "pin",
    bridge.PRE_V1201_MANIFESTLESS_RELEASES,
    ids=lambda pin: pin.tag.replace("/", "-"),
)
def test_pre_v1201_delivery_preview_accepts_exact_trees(
    tmp_path: Path,
    pin: bridge.HistoricReleasePin,
) -> None:
    repository = _historic_checkout(tmp_path, pin)
    adapter, service = _delivery_adapter(tmp_path, repository)
    service.commit = pin.commit
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)

    entries = adapter.build_and_preview_delivered_release(repository, {})

    assert "System/.installed-files.manifest" not in {entry.path for entry in entries}
    if pin.commit not in bridge._SHIPPED_SYMLINK_COMMITS:
        assert bridge._LEGACY_SHIPPED_SYMLINK_RELATIVE.as_posix() not in {
            entry.path for entry in entries
        }
    for entry in entries:
        apply_update.portable_contract.resolve(entry.path)


def _customize_v1181_package_json(package: Path) -> bytes:
    payload = json.loads(package.read_text(encoding="utf-8"))
    scripts = dict(payload.get("scripts") or {})
    scripts["keep-this"] = "echo custom"
    payload["scripts"] = scripts
    payload["description"] = str(payload.get("description") or "") + " (local vault)"
    payload["dexLocal"] = {"owner": "vault-owner", "keep": True}
    payload["homepage"] = "https://example.invalid/my-dex"
    customized = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
    package.write_bytes(customized)
    return customized


def _disconnected_v1181_vault(tmp_path: Path, pin: bridge.HistoricReleasePin) -> Path:
    """A downloaded copy: 1.18.1 core files, unrelated git, custom package.json."""

    source = _historic_checkout(tmp_path / "source", pin)
    vault = tmp_path / "downloaded-vault"
    shutil.copytree(source, vault, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    _customize_v1181_package_json(vault / "package.json")
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    _git(vault, "add", "--all")
    _git(vault, "commit", "--quiet", "-m", "downloaded dex copy with local notes")
    _git(vault, "remote", "add", "private", "https://example.invalid/private.git")
    _git(vault, "remote", "add", "upstream", "https://example.invalid/upstream.git")
    return vault


def test_merge_package_json_keeps_user_additions_and_takes_new_version() -> None:
    historic = (
        b'{\n  "name": "dex-pkm",\n  "version": "1.18.1",\n'
        b'  "scripts": {\n    "a": "one"\n  }\n}\n'
    )
    user = (
        b'{\n  "name": "dex-pkm",\n  "version": "1.18.1",\n'
        b'  "scripts": {\n    "a": "one",\n    "keep-this": "echo custom"\n  },\n'
        b'  "dexLocal": true\n}\n'
    )
    foundation = (
        b'{\n  "name": "dex-pkm",\n  "version": "1.81.16",\n'
        b'  "scripts": {\n    "b": "two"\n  }\n}\n'
    )
    merged = json.loads(bridge._merge_package_json(foundation, user, historic))
    assert merged["version"] == "1.81.16"
    assert merged["scripts"]["b"] == "two"
    assert merged["scripts"]["keep-this"] == "echo custom"
    assert merged["dexLocal"] is True


def test_package_rule_agrees_across_bridge_and_current_planner(tmp_path: Path) -> None:
    foundation = b'{"version":"1.97.37","name":"dex-pkm","scripts":{"shared":"dex"}}'
    user = b'{"version":"1.18.1","name":"custom","scripts":{"shared":"user","extra":"local"},"extra":true}'
    (tmp_path / "package.json").write_bytes(user)
    expected = {"version": "1.97.37", "name": "dex-pkm", "scripts": {"shared": "dex", "extra": "local"}, "extra": True}
    bridged = bridge._merge_package_json(foundation, user, b"{}")
    current = apply_update._compose_package_json(foundation, tmp_path)
    assert bridged == current
    assert json.loads(current) == expected


def test_package_compose_keeps_shipped_bytes_when_there_are_no_user_additions(
    tmp_path: Path,
) -> None:
    foundation = b'{\n  "name": "dex-pkm",\n  "version": "1.97.37"\n}'
    (tmp_path / "package.json").write_bytes(foundation)
    assert apply_update._compose_package_json(foundation, tmp_path) is foundation
    assert bridge._merge_package_json(foundation, foundation, b"{}") is foundation


def test_v1181_downloaded_copy_with_unrelated_git_and_custom_package_json(
    tmp_path: Path,
) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault = _disconnected_v1181_vault(tmp_path, pin)
    payload = _write_v1181_user_files(vault)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )

    assert bridge._matches_historic_package_origin(vault, pin) is False
    assert bridge._matches_historic_core_files(vault, pin) is True
    authorization = bridge._legacy_topology_authorization(vault, impossible_fallback)
    assert authorization is not None
    assert authorization.release == pin
    assert authorization.package_digest is None
    diff = bridge._package_json_diff(vault, pin)
    assert diff is not None
    assert "keep-this" in diff
    assert "dexLocal" in diff
    _assert_user_files_unchanged(vault, payload)

    historic_package = bridge._historic_package_bytes(vault, pin)
    assert historic_package is not None
    foundation = (
        b'{\n  "name": "dex-pkm",\n  "version": "1.81.16",\n'
        b'  "scripts": {\n    "meeting-sync": "node replacement"\n  }\n}\n'
    )
    merged = json.loads(
        bridge._merge_package_json(
            foundation,
            (vault / "package.json").read_bytes(),
            historic_package,
        )
    )
    assert merged["version"] == "1.81.16"
    assert merged["scripts"]["keep-this"] == "echo custom"
    assert merged["dexLocal"] == {"owner": "vault-owner", "keep": True}
    core_file = vault / "core" / "mcp" / "work_server.py"
    original_core = core_file.read_bytes()
    core_file.write_bytes(original_core + b"\n# tampered core file\n")
    mixed = bridge._legacy_topology_authorization(vault, impossible_fallback)
    assert mixed is not None
    assert mixed.release == pin
    assert mixed.match_score is not None
    assert mixed.match_score.different >= 1
    assert mixed.match_score.is_strong()
    core_file.write_bytes(original_core)
    _assert_user_files_unchanged(vault, payload)


def test_v1181_delivery_composer_merges_custom_package_json(tmp_path: Path) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    repository = _historic_checkout(tmp_path, pin)
    _customize_v1181_package_json(repository / "package.json")
    adapter, _service = _delivery_adapter(tmp_path, repository)
    _git(repository, "update-ref", "refs/dex/installed", pin.commit)
    foundation = (
        b'{\n  "name": "dex-pkm",\n  "version": "1.81.16",\n'
        b'  "private": true\n}\n'
    )

    with adapter._legacy_delivery_source():
        composer = apply_update.COMPOSERS["package.json"]
        merged = json.loads(composer(foundation, repository))

    assert merged["version"] == "1.81.16"
    assert merged["scripts"]["keep-this"] == "echo custom"
    assert merged["dexLocal"] == {"owner": "vault-owner", "keep": True}


def test_disconnected_unknown_layout_still_refuses(tmp_path: Path) -> None:
    vault = tmp_path / "unknown-download"
    vault.mkdir()
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    (vault / "package.json").write_text(
        '{"name":"dex-pkm","version":"1.18.1","scripts":{}}\n',
        encoding="utf-8",
    )
    notes = vault / "00-Inbox" / "private.md"
    notes.parent.mkdir(parents=True)
    notes.write_bytes(b"leave this note alone\n")
    _git(vault, "add", "--", "package.json")
    _git(vault, "commit", "--quiet", "-m", "unknown downloaded copy")
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    assert bridge._legacy_topology_authorization(vault, impossible_fallback) is None
    refusal = bridge._topology_refusal_detail(vault, "invalid-combined")
    assert "not one of the historic layouts this bridge knows how to start from" in refusal
    assert "too weak to start from" in refusal
    assert notes.read_bytes() == b"leave this note alone\n"


def _mixed_custom_v1181_vault(tmp_path: Path, pin: bridge.HistoricReleasePin) -> tuple:
    """Unrelated git, custom package.json, edited and missing core files, custom hook."""

    vault = _disconnected_v1181_vault(tmp_path, pin)
    payload = _write_v1181_user_files(vault)
    core_files = sorted(
        path
        for path in vault.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.relative_to(vault).parts[0] in {"core", ".scripts", "scripts"}
    )
    edited = core_files[:4]
    missing = core_files[4:7]
    for path in edited:
        path.write_bytes(path.read_bytes() + b"\n# vault-local change\n")
    for path in missing:
        path.unlink()
    hook = vault / ".claude" / "hooks" / "user-keep.cjs"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("module.exports = { keep: true };\n", encoding="utf-8")
    settings = vault / ".claude" / "settings.json"
    settings.write_text(
        json.dumps({"permissions": {"allow": ["Bash(echo custom)"]}, "keep": True})
        + "\n",
        encoding="utf-8",
    )
    return vault, payload, edited, missing, hook


def test_customised_downloaded_copy_authorizes_closest_release_and_classifies(
    tmp_path: Path,
) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault, payload, edited, missing, hook = _mixed_custom_v1181_vault(tmp_path, pin)
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )

    assert bridge._matches_historic_package_origin(vault, pin) is False
    assert bridge._matches_historic_core_files(vault, pin) is False
    authorization = bridge._legacy_topology_authorization(vault, impossible_fallback)
    assert authorization is not None
    assert authorization.release.commit in {
        item.commit for item in bridge.PRE_V1201_MANIFESTLESS_RELEASES
    }
    assert authorization.match_score is not None
    assert authorization.match_score.is_strong()
    assert "of" in authorization.match_score.format()
    classes = {
        item.relative: item.status
        for item in bridge._classify_historic_files(vault, authorization.release)
    }
    for path in edited:
        relative = path.relative_to(vault).as_posix()
        if relative in classes:
            assert classes[relative] == "customised"
    for path in missing:
        relative = path.relative_to(vault).as_posix()
        if relative in classes:
            assert classes[relative] == "missing"
    assert classes.get("package.json") == "merge"
    lines: list[str] = []
    bridge._emit_customisation_register(vault, authorization, lines.append)
    joined = "\n".join(lines)
    assert "Closest known Dex:" in joined
    assert "Files you customised" in joined
    assert "Settings files Dex will merge" in joined
    assert "missing here" in joined
    assert hook.read_text(encoding="utf-8") == "module.exports = { keep: true };\n"
    _assert_user_files_unchanged(vault, payload)


def test_filter_keeps_customised_skips_missing_and_patches_next_planner(
    tmp_path: Path,
) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault, payload, edited, missing, hook = _mixed_custom_v1181_vault(tmp_path, pin)
    foundation_planner = subprocess.run(
        [
            "git",
            "-C",
            str(Path(__file__).resolve().parents[2]),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._APPLY_UPDATE_RELATIVE}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched = bridge._patch_foundation_apply_update(foundation_planner)
    assert b"customised relative to the installed release" in patched
    assert b"missing from the live install; not recreated" in patched
    assert b"not in the installed Dex release; left in place" in patched
    assert b"symlink kept; Dex will not follow or write through it" in patched
    assert b"symlinked parent " in patched
    assert b"System/.installed-files.manifest" in patched
    assert b".dex-new" in patched
    foundation_walker = subprocess.run(
        [
            "git",
            "-C",
            str(Path(__file__).resolve().parents[2]),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._FILESYSTEM_RELATIVE}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched_walker = bridge._patch_foundation_filesystem(foundation_walker)
    assert b"DEFAULT_MAX_ENTRIES = 2_000_000" in patched_walker
    foundation_service = subprocess.run(
        [
            "git",
            "-C",
            str(Path(__file__).resolve().parents[2]),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._SERVICE_RELATIVE}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched_service = bridge._patch_foundation_service(foundation_service)
    assert b"so Dex will not apply an update from a partial list" in patched_service
    assert b"filesystem inventory reached its configured entry bound" in patched_service
    assert b"vault_file_entries_omitted" in patched_service

    plan = apply_update.UpdatePlan(
        (
            apply_update.PlanEntry(edited[0].relative_to(vault).as_posix(), b"new-core\n", 0o644),
            apply_update.PlanEntry(missing[0].relative_to(vault).as_posix(), b"recreated\n", 0o644),
            apply_update.PlanEntry("core/brand-new.py", b"NEW = True\n", 0o644),
            apply_update.PlanEntry(bridge._APPLY_UPDATE_RELATIVE, foundation_planner, 0o644),
            apply_update.PlanEntry(bridge._FILESYSTEM_RELATIVE, foundation_walker, 0o644),
            apply_update.PlanEntry(bridge._SERVICE_RELATIVE, foundation_service, 0o644),
        ),
        (
            edited[0].relative_to(vault).as_posix(),
            missing[0].relative_to(vault).as_posix(),
            "core/brand-new.py",
            bridge._APPLY_UPDATE_RELATIVE,
            bridge._FILESYSTEM_RELATIVE,
            bridge._SERVICE_RELATIVE,
        ),
        (),
        (),
        (),
        (),
        (),
        (),
    )
    filtered = bridge._filter_customised_delivery_plan(
        plan, vault, pin, apply_update.UpdatePlan
    )
    relatives = {entry.relative: entry.content for entry in filtered.entries}
    edited_relative = edited[0].relative_to(vault).as_posix()
    assert edited_relative not in relatives
    assert f"{edited_relative}.dex-new" in relatives
    assert relatives[f"{edited_relative}.dex-new"] == b"new-core\n"
    assert missing[0].relative_to(vault).as_posix() not in relatives
    assert relatives["core/brand-new.py"] == b"NEW = True\n"
    assert relatives[bridge._APPLY_UPDATE_RELATIVE] == patched
    assert relatives[bridge._FILESYSTEM_RELATIVE] == patched_walker
    assert relatives[bridge._SERVICE_RELATIVE] == patched_service
    assert edited_relative in filtered.kept
    assert missing[0].relative_to(vault).as_posix() in filtered.kept
    assert hook.read_text(encoding="utf-8") == "module.exports = { keep: true };\n"
    _assert_user_files_unchanged(vault, payload)


def test_filter_keeps_shipped_file_under_symlinked_parent(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    outside = tmp_path / "product" / "calendar-setup"
    outside.mkdir(parents=True)
    skill = outside / "SKILL.md"
    skill.write_text("user product skill\n", encoding="utf-8")
    parent = vault / ".claude" / "skills" / "calendar-setup"
    parent.parent.mkdir(parents=True)
    parent.symlink_to(outside)
    relative = ".claude/skills/calendar-setup/SKILL.md"
    plan = apply_update.UpdatePlan(
        (apply_update.PlanEntry(relative, b"# shipped Dex skill\n", 0o644),),
        (relative,),
        (),
        (),
        (),
        (),
        (),
        (),
    )

    filtered = bridge._filter_symlinked_parent_delivery_plan(
        plan, vault, apply_update.UpdatePlan
    )

    assert relative not in {entry.relative for entry in filtered.entries}
    assert relative not in filtered.replaced
    assert relative in filtered.kept
    reasons = dict(filtered.kept_reasons)
    assert "symlinked parent" in reasons[relative]
    assert parent.is_symlink()
    assert skill.read_text(encoding="utf-8") == "user product skill\n"


def test_filter_honours_customised_vault_and_lists_every_write(
    tmp_path: Path,
) -> None:
    """Deletes and overwrites follow the official historic tree, not the live Git history."""

    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault = _historic_checkout(tmp_path, pin)
    agents = vault / ".agents" / "skills" / "anthropic-xlsx" / "SKILL.md"
    agents.parent.mkdir(parents=True)
    agents.write_text("# user anthropic skill\n", encoding="utf-8")
    extra_skill = vault / ".claude" / "skills" / "user-keep" / "SKILL.md"
    extra_skill.parent.mkdir(parents=True, exist_ok=True)
    extra_skill.write_text("# user skill\n", encoding="utf-8")
    hook = vault / ".claude" / "hooks" / "session-start.sh"
    original_hook = hook.read_bytes()
    hook.write_bytes(original_hook + b"\n# user cron\n")
    gitignore = vault / ".gitignore"
    gitignore.write_bytes(gitignore.read_bytes() + b"\n# user ignore\n")
    untouched = vault / ".claude" / "hooks" / "session-end.sh"
    untouched_bytes = untouched.read_bytes()
    occupying = vault / ".claude" / "hooks" / "user-keep.cjs"
    occupying.write_text("module.exports = { keep: true };\n", encoding="utf-8")
    manifest = vault / "System" / ".installed-files.manifest"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    stale_manifest = b"# stale user-side installed-files list\n"
    manifest.write_bytes(stale_manifest)
    shipped_manifest = b"# shipped foundation installed-files list\n"
    (vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE).parent.mkdir(parents=True, exist_ok=True)
    (vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE).write_text(
        "/* leftover after split */\n", encoding="utf-8"
    )

    assert bridge._legacy_topology_authorization(vault) is None
    closest = bridge._closest_historic_release(vault)
    assert closest is not None
    assert closest.commit == pin.commit

    agents_relative = agents.relative_to(vault).as_posix()
    extra_relative = extra_skill.relative_to(vault).as_posix()
    hook_relative = hook.relative_to(vault).as_posix()
    gitignore_relative = gitignore.relative_to(vault).as_posix()
    untouched_relative = untouched.relative_to(vault).as_posix()
    occupying_relative = occupying.relative_to(vault).as_posix()
    manifest_relative = manifest.relative_to(vault).as_posix()
    plan = apply_update.UpdatePlan(
        (
            apply_update.PlanEntry(agents_relative, None, 0o644),
            apply_update.PlanEntry(extra_relative, None, 0o644),
            apply_update.PlanEntry(hook_relative, b"#!/bin/sh\n# shipped\n", 0o755),
            apply_update.PlanEntry(gitignore_relative, b"# shipped ignore\n", 0o644),
            apply_update.PlanEntry(untouched_relative, b"#!/bin/sh\n# new end\n", 0o755),
            apply_update.PlanEntry(occupying_relative, b"module.exports = { dex: true };\n", 0o644),
            apply_update.PlanEntry(manifest_relative, shipped_manifest, 0o644),
        ),
        (hook_relative, gitignore_relative, untouched_relative, occupying_relative),
        (),
        (),
        (agents_relative, extra_relative),
        (),
        (),
        (),
    )
    filtered = bridge._filter_customised_delivery_plan(
        plan, vault, pin, apply_update.UpdatePlan
    )
    relatives = {entry.relative: entry.content for entry in filtered.entries}
    assert agents_relative not in relatives
    assert extra_relative not in relatives
    assert hook_relative not in relatives
    assert gitignore_relative not in relatives
    assert occupying_relative not in relatives
    assert relatives[untouched_relative] == b"#!/bin/sh\n# new end\n"
    assert relatives[manifest_relative] == shipped_manifest
    assert f"{manifest_relative}.dex-new" not in relatives
    assert relatives[f"{hook_relative}.dex-new"] == b"#!/bin/sh\n# shipped\n"
    assert relatives[f"{occupying_relative}.dex-new"] == (
        b"module.exports = { dex: true };\n"
    )
    assert f"{gitignore_relative}.dex-new" not in relatives
    assert agents_relative in filtered.kept
    assert extra_relative in filtered.kept
    assert hook_relative in filtered.kept
    assert gitignore_relative in filtered.kept
    assert occupying_relative in filtered.kept
    assert agents_relative not in filtered.pruned
    assert extra_relative not in filtered.pruned
    assert hook.read_bytes() == original_hook + b"\n# user cron\n"
    assert gitignore.read_bytes().endswith(b"# user ignore\n")
    assert untouched.read_bytes() == untouched_bytes
    assert occupying.read_text(encoding="utf-8") == "module.exports = { keep: true };\n"

    report = bridge._honour_report_from_plan(filtered, vault, pin)
    lines: list[str] = []
    bridge._emit_delivery_honour_report(report, lines.append)
    preview = "\n".join(lines)
    assert f"This update will overwrite {len(report.overwrites)} files" in preview
    assert f"This update will delete {len(report.deletes)} Dex files" in preview
    assert "kept, with Dex's new version saved beside them as .dex-new" in preview
    assert f"  {untouched_relative}" in preview
    assert f"  {hook_relative} → {hook_relative}.dex-new" in preview
    assert f"  {occupying_relative} → {occupying_relative}.dex-new" in preview
    assert f"  {agents_relative}" in preview
    assert f"  {extra_relative}" in preview
    assert f"  {gitignore_relative}" in preview
    assert agents_relative not in report.deletes
    assert extra_relative not in report.deletes
    assert hook_relative not in report.overwrites
    assert gitignore_relative not in report.overwrites
    assert occupying_relative not in report.overwrites
    assert untouched_relative in report.overwrites
    assert manifest_relative in report.overwrites
    assert manifest.read_bytes() == stale_manifest


def test_weak_core_match_still_refuses_and_prints_score(tmp_path: Path) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault = _disconnected_v1181_vault(tmp_path, pin)
    core_files = [
        path
        for path in vault.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.relative_to(vault).parts[0] in {"core", ".scripts", "scripts"}
    ]
    for path in core_files[3:]:
        path.unlink()
    for path in core_files[:3]:
        path.write_bytes(b"not dex\n")
    impossible_fallback = replace(
        bridge.LEGACY_TOPOLOGY_FOUNDATION,
        tag="v9.9.9",
        commit="0" * 40,
        tree="0" * 40,
    )
    assert bridge._legacy_topology_authorization(vault, impossible_fallback) is None
    refusal = bridge._topology_refusal_detail(vault, "invalid-combined")
    assert "too weak to start from" in refusal
    assert " of " in refusal


def test_rewrite_pinned_migrator_keeps_shortcuts_and_excluded_trees() -> None:
    original = subprocess.run(
        [
            "git",
            "-C",
            str(Path(__file__).resolve().parents[2]),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._TOPOLOGY_MIGRATOR_RELATIVE.as_posix()}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched = bridge._rewrite_pinned_migrator(original)
    assert b"P2 refused symlinked vault entries" not in patched
    assert b"symlink kept; Dex will not follow or write through it" in patched
    assert b".claude/worktrees" in patched
    assert b"DEX_CUSTOMISED_PATHS_FILE" in patched
    assert b"does not share Dex Git history" in patched
    assert b"paths: fromEnv" in patched


def test_split_preview_keeps_shortcuts_and_puts_user_extensions_on_the_user_side() -> None:
    """The split preview must keep the amendment 744 classification rules."""

    assert apply_update.USER_EXTENSION_BRAIN_PREFIXES == (
        ".agents/skills/",
        ".claude/skills/",
        ".claude/hooks/",
        ".claude/worktrees/",
    )
    original = subprocess.run(
        [
            "git",
            "-C",
            str(Path(__file__).resolve().parents[2]),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._TOPOLOGY_MIGRATOR_RELATIVE.as_posix()}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched = bridge._rewrite_pinned_migrator(original)
    assert b"symlink kept; Dex will not follow or write through it" in patched
    assert b".claude/worktrees" in patched
    assert b"does not share Dex Git history" in patched
    assert b"Customised Dex files are listed in the rescue preview" in patched
    assert bridge._USER_CONTENT_KEEP_PREFIXES == (
        ".agents/skills/",
        ".claude/skills/",
        ".claude/hooks/",
        ".claude/worktrees/",
    )
    patched_planner = bridge._patch_foundation_apply_update(
        subprocess.run(
            [
                "git",
                "-C",
                str(Path(__file__).resolve().parents[2]),
                "show",
                f"{bridge.FOUNDATION.commit}:{bridge._APPLY_UPDATE_RELATIVE}",
            ],
            check=True,
            capture_output=True,
        ).stdout
    )
    assert b"customised relative to the installed release" in patched_planner
    assert b"not in the installed Dex release; left in place" in patched_planner


def test_downloaded_bridge_does_not_treat_temp_parent_as_dex_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    download = tmp_path / "dex-update-bridge.abc123"
    download.mkdir()
    script = download / "dex-update-bridge.py"
    script.write_text("# downloaded rescue\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    planted = tmp_path / "core" / "migrations" / "v1-to-v2-brain-vault-split.cjs"
    planted.parent.mkdir(parents=True)
    planted.write_text(
        "P2 refused symlinked vault entries\n"
        "// symlink kept; Dex will not follow or write through it\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(bridge, "__file__", str(script))
    assert bridge._bridge_checkout_root() is None


def test_downloaded_bridge_named_scripts_does_not_use_a_planted_migrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rescue saved as scripts/dex_update_bridge.py under a fake .git is not Dex."""

    root = tmp_path / "plant"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    script = scripts / "dex_update_bridge.py"
    script.write_text("# downloaded rescue\n", encoding="utf-8")
    (root / ".git").mkdir()
    planted = root / "core" / "migrations" / "v1-to-v2-brain-vault-split.cjs"
    planted.parent.mkdir(parents=True)
    planted.write_text(
        "P2 refused symlinked vault entries\n"
        "// symlink kept; Dex will not follow or write through it\n"
        "process.exit(42);\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(bridge, "__file__", str(script))
    assert bridge._bridge_checkout_root() is None
    original = subprocess.run(
        [
            "git",
            "-C",
            str(Path(__file__).resolve().parents[2]),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._TOPOLOGY_MIGRATOR_RELATIVE.as_posix()}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched = bridge._patch_foundation_migrator(original)
    assert b"process.exit(42);" not in patched
    assert b"symlink kept; Dex will not follow or write through it" in patched


def test_downloaded_bridge_named_scripts_does_not_use_working_tree_migrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real v1.81.16 Git store still cannot supply a planted working-tree converter."""

    source = Path(__file__).resolve().parents[2]
    plant = tmp_path / "plant"
    subprocess.run(
        ["git", "clone", "--quiet", "--shared", "--no-checkout", str(source), str(plant)],
        check=True,
    )
    scripts = plant / "scripts"
    scripts.mkdir(parents=True)
    script = scripts / "dex_update_bridge.py"
    script.write_text("# downloaded rescue\n", encoding="utf-8")
    planted = plant / "core" / "migrations" / "v1-to-v2-brain-vault-split.cjs"
    planted.parent.mkdir(parents=True)
    planted.write_text(
        "P2 refused symlinked vault entries\n"
        "// symlink kept; Dex will not follow or write through it\n"
        "process.exit(42);\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(bridge, "__file__", str(script))
    root = bridge._bridge_checkout_root()
    assert root == plant.resolve()
    original = subprocess.run(
        [
            "git",
            "-C",
            str(source),
            "show",
            f"{bridge.FOUNDATION.commit}:{bridge._TOPOLOGY_MIGRATOR_RELATIVE.as_posix()}",
        ],
        check=True,
        capture_output=True,
    ).stdout
    patched = bridge._patch_foundation_migrator(original)
    assert b"process.exit(42);" not in patched
    assert b"symlink kept; Dex will not follow or write through it" in patched


def test_in_repo_bridge_still_finds_the_dex_checkout() -> None:
    root = bridge._bridge_checkout_root()
    assert root is not None
    assert (root / "scripts" / "dex_update_bridge.py").is_file()
    assert (root / bridge._TOPOLOGY_MIGRATOR_RELATIVE).is_file()


def test_rollback_incomplete_update_refuses_changed_notes(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    _git(vault, "config", "user.name", "Dex Tests")
    _git(vault, "config", "user.email", "update@example.com")
    note = vault / "note.md"
    note.write_text("before\n", encoding="utf-8")
    _git(vault, "add", "--", "note.md")
    _git(vault, "commit", "--quiet", "-m", "before")
    _git(vault, "tag", "backup-before-dex-update-20260101-010101")
    note.write_text("after\n", encoding="utf-8")
    _git(vault, "add", "--", "note.md")
    _git(vault, "commit", "--quiet", "-m", "after")
    journal = vault / "System" / ".dex" / "migration-v2-state.json"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "mode": "auto",
                "status": "starting",
                "phase": "P2",
                "lastCompleted": "P1",
                "nextPhase": 2,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    class _Service:
        def restore_topology_migration(self, root: Path) -> dict[str, object]:
            raise RuntimeError(
                "topology migration refused: unsupported migrator mode --restore"
            )

    with pytest.raises(bridge.BridgeError, match="changed since the backup"):
        bridge._rollback_incomplete_update(
            vault,
            _Service(),  # type: ignore[arg-type]
            output_fn=lambda _message: None,
        )
    assert note.read_text(encoding="utf-8") == "after\n"
    assert journal.exists()


def test_historic_release_paths_are_the_closed_tree(tmp_path: Path) -> None:
    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault = _historic_checkout(tmp_path, pin)
    paths = bridge._historic_release_paths(vault, pin)
    assert "core/mcp/work_server.py" in paths
    assert ".claude/worktrees/snapshot/cloned-core.js" not in paths
    assert ".claude/skills/keep-this-skill/SKILL.md" not in paths


_P2_STARTING_JOURNAL = {
    "schemaVersion": 1,
    "mode": "auto",
    "status": "starting",
    "phase": "P2",
    "lastCompleted": "P1",
    "nextPhase": 2,
}


@contextmanager
def _real_v18116_lifecycle_service(tmp_path: Path, *, patch_keep_policy: bool = False):
    """Load the pinned v1.81.16 lifecycle for one test, then restore this process's core."""

    source = tmp_path / "foundation-v18116"
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--no-checkout",
            str(Path(__file__).resolve().parents[2]),
            str(source),
        ],
        check=True,
    )
    _git(source, "checkout", "--quiet", "--detach", bridge.FOUNDATION.commit)
    if patch_keep_policy:
        apply_path = source / bridge._APPLY_UPDATE_RELATIVE
        apply_path.write_bytes(
            bridge._patch_foundation_apply_update(apply_path.read_bytes())
        )
        walker_path = source / bridge._FILESYSTEM_RELATIVE
        walker_path.write_bytes(
            bridge._patch_foundation_filesystem(walker_path.read_bytes())
        )
        service_path = source / bridge._SERVICE_RELATIVE
        service_path.write_bytes(
            bridge._patch_foundation_service(service_path.read_bytes())
        )
    saved_modules = {
        name: module
        for name, module in sys.modules.items()
        if name == "core" or name.startswith("core.")
    }
    saved_path = list(sys.path)
    try:
        yield bridge._load_lifecycle_service(source)
    finally:
        for name in tuple(sys.modules):
            if name == "core" or name.startswith("core."):
                del sys.modules[name]
        sys.path[:] = saved_path
        sys.modules.update(saved_modules)


@pytest.mark.parametrize("customise", [False, True])
@pytest.mark.parametrize("native", [False, True], ids=["missing-converter", "native-transport"])
def test_real_historic_split_preview_stays_valid_after_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, customise: bool, native: bool
) -> None:
    if bridge._trusted_executable("node") is None:
        pytest.skip("trusted system Node.js is required for the foundation topology migrator")
    pin = (
        bridge.NATIVE_MIGRATOR_TRANSPORT_RELEASES[0]
        if native
        else next(pin for pin in bridge.MANIFESTLESS_SEMANTIC_RELEASES if pin.tag == "v1.51.0")
    )
    vault = _historic_checkout(tmp_path, pin)
    _git(vault, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
    _git(vault, "update-ref", "refs/remotes/origin/release", pin.commit)
    relative = "core/mcp/work_server.py"
    work_server = vault / relative
    if customise:
        work_server.write_bytes(work_server.read_bytes() + b"\n# custom note\n")
    with _real_v18116_lifecycle_service(tmp_path) as service:
        for key, value in bridge._bridge_environment().items():
            monkeypatch.setenv(key, value)
        first = service.build_and_preview_topology_migration(vault)
        assert first["approval_token"]
        assert _git(vault, "tag", "--list", "backup-before-*") == ""
        assert bridge._backup_vault_before_write(vault, lambda _line: None)
        second = service.build_and_preview_topology_migration(vault)
        assert first == second
        another = vault / ".scripts" / "auto-link-people.cjs"
        another.write_bytes(another.read_bytes() + b"\n// custom note\n")
        with pytest.raises(RuntimeError, match="the dry-run report changed since approval"):
            service.execute_approved_topology_migration(vault, first["preview"], first["approval_token"])
        assert not (vault / ".dex/brain.git").exists()


def test_native_transport_binds_its_report_inputs_without_an_inherited_path_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if bridge._trusted_executable("node") is None:
        pytest.skip("trusted system Node.js is required for the foundation topology migrator")
    pin = bridge.NATIVE_MIGRATOR_TRANSPORT_RELEASES[0]
    vault = _historic_checkout(tmp_path, pin)
    _git(vault, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
    _git(vault, "update-ref", "refs/remotes/origin/release", pin.commit)
    assert (vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE).is_file()
    assert bridge._legacy_topology_authorization(vault) is None
    assert bridge._native_transport_release(vault) == pin
    with _real_v18116_lifecycle_service(tmp_path) as service:
        for key, value in bridge._bridge_environment().items():
            monkeypatch.setenv(key, value)
        monkeypatch.delenv("DEX_CUSTOMISED_PATHS_FILE", raising=False)
        first = service.build_and_preview_topology_migration(vault)
        assert first["approval_token"]
        assert _git(vault, "tag", "--list", "backup-before-*") == ""
        assert bridge._backup_vault_before_write(vault, lambda _line: None)
        assert _git(vault, "tag", "--list", "backup-before-*") != ""
        second = service.build_and_preview_topology_migration(vault)
        assert first == second
        assert not (vault / ".dex/brain.git").exists()


def test_leftover_p2_undo_then_real_v18116_split_preview(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Undo leftover starting/P2 with the real v1.81.16 engine, then dry-run.

    The delivered 1.81.16 lifecycle refuses ``--restore``. The bridge must
    still clear the leftover scan and continue into a fresh split preview
    by running the pinned migrator itself.
    """

    if bridge._trusted_executable("node") is None:
        pytest.skip("trusted system Node.js is required for the foundation topology migrator")

    pin = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault = _historic_checkout(tmp_path, pin)
    _git(vault, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
    _git(vault, "update-ref", "refs/remotes/origin/release", pin.commit)
    inbox = vault / "00-Inbox"
    inbox.mkdir(exist_ok=True)
    note = inbox / "keep-me.md"
    note.write_text("keep me\n", encoding="utf-8")
    skill = vault / ".claude" / "skills" / "user-skill" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text("user skill stays\n", encoding="utf-8")
    _git(vault, "add", "-A")
    _git(vault, "commit", "--quiet", "-m", "user notes before the backup tag")
    _git(vault, "tag", "backup-before-dex-update-20261207-120000")

    journal = vault / "System" / ".dex" / "migration-v2-state.json"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(json.dumps(_P2_STARTING_JOURNAL, indent=2) + "\n", encoding="utf-8")
    snapshot = vault / "System" / "backups" / "pre-split"
    snapshot.mkdir(parents=True)
    (snapshot / "CLAUDE.md").write_text("p1 snapshot\n", encoding="utf-8")
    late_note = vault / "00-Inbox" / "after-backup.md"
    late_note.parent.mkdir(parents=True, exist_ok=True)
    late_note.write_text("written after the backup tag\n", encoding="utf-8")

    with _real_v18116_lifecycle_service(tmp_path) as service:
        _run_leftover_p2_undo_then_split_preview(
            vault,
            service,
            monkeypatch,
            journal,
            snapshot,
            note,
            skill,
            late_note,
        )


def _run_leftover_p2_undo_then_split_preview(
    vault: Path,
    service: bridge._FoundationLifecycleService,
    monkeypatch: pytest.MonkeyPatch,
    journal: Path,
    snapshot: Path,
    note: Path,
    skill: Path,
    late_note: Path,
) -> None:
    with pytest.raises(RuntimeError, match="unsupported migrator mode --restore"):
        service._engine._migrator_command(vault, "--restore")

    leftover = json.loads(journal.read_text(encoding="utf-8"))
    assert leftover["status"] == "starting"
    assert leftover["phase"] == "P2"
    assert leftover["lastCompleted"] == "P1"

    for key, value in bridge._bridge_environment().items():
        monkeypatch.setenv(key, value)

    outputs: list[str] = []

    def answers(prompt: str) -> str:
        if "scan step after the snapshot" in prompt:
            return bridge._APPROVAL_WORD
        return "no"

    with pytest.raises(bridge.BridgeError, match="not approved"):
        bridge.run_bridge(
            vault,
            service,
            fetch_foundation=lambda _vault, _pin: pytest.fail(
                "release fetch must not happen before the split preview is approved"
            ),
            input_fn=answers,
            output_fn=outputs.append,
        )

    preview = "\n".join(outputs)
    assert "recover-interrupted-split" in preview
    assert "backup-before-dex-update-20261207-120000" in preview
    assert "brain-vault-topology-migration" in preview
    assert "unsupported migrator mode --restore" not in preview
    assert not journal.exists()
    leftover_snapshot = snapshot / "CLAUDE.md"
    assert (
        not leftover_snapshot.exists()
        or leftover_snapshot.read_text(encoding="utf-8") != "p1 snapshot\n"
    )
    assert note.read_text(encoding="utf-8") == "keep me\n"
    assert skill.read_text(encoding="utf-8") == "user skill stays\n"
    assert late_note.read_text(encoding="utf-8") == "written after the backup tag\n"
    assert bridge._interrupted_p2_starting_state(vault) is None


def _post_split_vault_with_skill_symlink(
    tmp_path: Path,
    historic: bridge.HistoricReleasePin,
) -> tuple[Path, Path, Path]:
    """Build a finished split whose skill folder is a shortcut outside the vault."""

    repo = Path(__file__).resolve().parents[2]
    vault = tmp_path / "post-split-vault"
    (vault / "System" / ".dex").mkdir(parents=True)
    (vault / ".dex").mkdir()
    _git(vault, "init", "--quiet")
    brain = vault / ".dex" / "brain.git"
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--bare",
            str(repo),
            str(brain),
        ],
        check=True,
    )
    _git(brain, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
    _git(brain, "update-ref", "refs/dex/installed", historic.commit)
    (vault / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    (brain / "dex-brain-v2").write_text(
        json.dumps({"role": "brain", "installed": historic.commit}) + "\n",
        encoding="utf-8",
    )
    (vault / "System" / ".dex" / "topology.json").write_text(
        json.dumps(
            {
                "topology": "brain-vault-split",
                "vaultGitDir": ".git",
                "brainGitDir": ".dex/brain.git",
                "installedRelease": historic.commit,
                "environment": {"DEX_VAULT": str(vault.resolve())},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (vault / "System" / ".dex" / "migration-v2-state.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "complete",
                "phase": "P9",
                "lastCompleted": "P9",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    archive = vault / ".dex" / "pre-split-archive.git"
    archive.mkdir()
    _git(archive, "init", "--bare", "--quiet")
    (archive / "dex-pre-split-v2-archive.json").write_text("{}\n", encoding="utf-8")
    outside = tmp_path / "product" / "calendar-setup"
    outside.mkdir(parents=True)
    skill = outside / "SKILL.md"
    skill.write_text("user product skill\n", encoding="utf-8")
    parent = vault / ".claude" / "skills" / "calendar-setup"
    parent.parent.mkdir(parents=True)
    parent.symlink_to(outside)
    return vault, parent, skill


def test_completed_split_skill_symlink_resumes_into_real_v18116_update_preview(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A finished split with skill shortcuts goes to the real 1.81.16 preview.

    Dave's copy finished P0–P3 with status complete, then the v1.81.16
    planner refused to write under ``.claude/skills/calendar-setup``. The
    rescue must skip those files, list them as kept, leave the shortcut
    in place, and not run the split again.
    """

    historic = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault, parent, skill = _post_split_vault_with_skill_symlink(tmp_path, historic)
    with _real_v18116_lifecycle_service(tmp_path) as service:
        _run_completed_split_skill_symlink_update_preview(
            tmp_path, historic, vault, parent, skill, service, monkeypatch
        )


def _run_completed_split_skill_symlink_update_preview(
    tmp_path: Path,
    historic: bridge.HistoricReleasePin,
    vault: Path,
    parent: Path,
    skill: Path,
    service: bridge._FoundationLifecycleService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    topology = service.build_and_preview_topology_migration(vault)
    assert topology.get("topology") in {"brain-vault-split", "post-split"}
    assert topology.get("approval_token") is None

    if bridge._trusted_executable("node") is not None:
        combined_root = tmp_path / "combined-root"
        combined_root.mkdir()
        combined = _historic_checkout(combined_root, historic)
        _git(combined, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
        _git(combined, "update-ref", "refs/remotes/origin/release", historic.commit)
        combined_outside = tmp_path / "combined-product" / "calendar-setup"
        combined_outside.mkdir(parents=True)
        (combined_outside / "SKILL.md").write_text(
            "user product skill\n", encoding="utf-8"
        )
        combined_parent = combined / ".claude" / "skills" / "calendar-setup"
        if combined_parent.exists() or combined_parent.is_symlink():
            if combined_parent.is_dir() and not combined_parent.is_symlink():
                shutil.rmtree(combined_parent)
            else:
                combined_parent.unlink()
        combined_parent.parent.mkdir(parents=True, exist_ok=True)
        combined_parent.symlink_to(combined_outside)
        for key, value in bridge._bridge_environment().items():
            monkeypatch.setenv(key, value)
        combined_topology = service.build_and_preview_topology_migration(combined)
        assert combined_topology.get("topology") == "combined"
        assert combined_parent.is_symlink()
        assert (combined_outside / "SKILL.md").read_text(
            encoding="utf-8"
        ) == "user product skill\n"

    def fetch_foundation(vault_root: Path, pin: bridge.ReleasePin) -> None:
        brain = Path(vault_root) / ".dex" / "brain.git"
        _git(brain, "update-ref", f"refs/tags/{pin.tag}", pin.tag_object)
        _git(brain, "update-ref", "refs/remotes/upstream/release", pin.commit)

    for key, value in bridge._bridge_environment().items():
        monkeypatch.setenv(key, value)

    outputs: list[str] = []

    def answers(prompt: str) -> str:
        if "separate its code" in prompt:
            pytest.fail("a finished split must not run the split again")
        return "no"

    with pytest.raises(bridge.BridgeError, match="not approved"):
        bridge.run_bridge(
            vault,
            service,
            fetch_foundation=fetch_foundation,
            input_fn=answers,
            output_fn=outputs.append,
        )

    preview = "\n".join(outputs)
    assert "Files under a shortcut you kept" in preview
    assert "  .claude/skills/calendar-setup/SKILL.md" in preview
    assert "unsupported migrator mode" not in preview
    delivery = next(
        json.loads(line)
        for line in outputs
        if line.startswith("{") and '"writes"' in line
    )
    write_paths = [
        item["path"]
        for item in delivery["writes"]
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    ]
    assert ".claude/skills/calendar-setup/SKILL.md" not in write_paths
    assert parent.is_symlink()
    assert skill.read_text(encoding="utf-8") == "user product skill\n"
    assert service.symlinked_parent_keeps
    assert any(
        path == ".claude/skills/calendar-setup/SKILL.md"
        for path, _reason in service.symlinked_parent_keeps
    )


def _post_split_customised_v1181_vault(
    tmp_path: Path,
    historic: bridge.HistoricReleasePin,
) -> tuple[Path, dict[str, Path]]:
    """Finished split of a 1.18.1 copy with user skills, a custom hook, and .gitignore."""

    vault = _historic_checkout(tmp_path / "custom-src", historic)
    _git(vault, "config", "user.name", "Dex Tests")
    _git(vault, "config", "user.email", "update@example.com")
    brain = vault / ".dex" / "brain.git"
    brain.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--bare",
            str(vault),
            str(brain),
        ],
        check=True,
    )
    _git(brain, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
    _git(brain, "update-ref", "refs/dex/installed", historic.commit)
    agents = vault / ".agents" / "skills" / "anthropic-xlsx" / "SKILL.md"
    agents.parent.mkdir(parents=True)
    agents.write_text("# user anthropic skill\n", encoding="utf-8")
    extra_skill = vault / ".claude" / "skills" / "user-keep" / "SKILL.md"
    extra_skill.parent.mkdir(parents=True, exist_ok=True)
    extra_skill.write_text("# user skill\n", encoding="utf-8")
    hook = vault / ".claude" / "hooks" / "session-start.sh"
    hook.write_bytes(hook.read_bytes() + b"\n# user cron\n")
    gitignore = vault / ".gitignore"
    gitignore.write_bytes(gitignore.read_bytes() + b"\n# user ignore\n")
    settings = vault / ".claude" / "settings.json"
    payload = json.loads(settings.read_text(encoding="utf-8"))
    payload["keep"] = True
    settings.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    (vault / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    (brain / "dex-brain-v2").write_text(
        json.dumps({"role": "brain", "installed": historic.commit}) + "\n",
        encoding="utf-8",
    )
    (vault / "System" / ".dex").mkdir(parents=True, exist_ok=True)
    (vault / "System" / ".dex" / "topology.json").write_text(
        json.dumps(
            {
                "topology": "brain-vault-split",
                "vaultGitDir": ".git",
                "brainGitDir": ".dex/brain.git",
                "installedRelease": historic.commit,
                "environment": {"DEX_VAULT": str(vault.resolve())},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (vault / "System" / ".dex" / "migration-v2-state.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "complete",
                "phase": "P9",
                "lastCompleted": "P9",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    archive = vault / ".dex" / "pre-split-archive.git"
    archive.mkdir(exist_ok=True)
    _git(archive, "init", "--bare", "--quiet")
    (archive / "dex-pre-split-v2-archive.json").write_text("{}\n", encoding="utf-8")
    migrator = vault / bridge._TOPOLOGY_MIGRATOR_RELATIVE
    migrator.parent.mkdir(parents=True, exist_ok=True)
    migrator.write_text("/* leftover after split */\n", encoding="utf-8")
    return vault, {
        "agents": agents,
        "extra_skill": extra_skill,
        "hook": hook,
        "gitignore": gitignore,
        "settings": settings,
    }


def test_completed_split_honours_customised_files_in_real_v18116_update_preview(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A finished split keeps user skills and customised hooks on the real 1.81.16 planner.

    Dave's copy resumed at the v1.81.16 preview. The machine-readable write list
    wanted to delete ``.agents/skills`` and overwrite customised hooks. APPLY
    was not typed. The rescue must drop those deletes, keep customised files,
    save Dex's new bytes as ``.dex-new``, list every group in the text
    preview, and not run the split again.
    """

    historic = bridge.PRE_V1201_MANIFESTLESS_RELEASES[1]
    vault, files = _post_split_customised_v1181_vault(tmp_path, historic)
    stale_manifest = vault / "System" / ".installed-files.manifest"
    stale_manifest.parent.mkdir(parents=True, exist_ok=True)
    stale_manifest.write_bytes(b"# stale user-side installed-files list\n")
    hook_bytes = files["hook"].read_bytes()
    gitignore_bytes = files["gitignore"].read_bytes()
    agents_bytes = files["agents"].read_bytes()
    extra_bytes = files["extra_skill"].read_bytes()
    with _real_v18116_lifecycle_service(tmp_path) as service:
        topology = service.build_and_preview_topology_migration(vault)
        assert topology.get("topology") in {"brain-vault-split", "post-split"}
        assert topology.get("approval_token") is None

        def fetch_foundation(vault_root: Path, pin: bridge.ReleasePin) -> None:
            brain = Path(vault_root) / ".dex" / "brain.git"
            _git(brain, "update-ref", f"refs/tags/{pin.tag}", pin.tag_object)
            _git(brain, "update-ref", "refs/remotes/upstream/release", pin.commit)

        for key, value in bridge._bridge_environment().items():
            monkeypatch.setenv(key, value)

        outputs: list[str] = []

        def answers(prompt: str) -> str:
            if "separate its code" in prompt:
                pytest.fail("a finished split must not run the split again")
            return "no"

        with pytest.raises(bridge.BridgeError, match="not approved"):
            bridge.run_bridge(
                vault,
                service,
                fetch_foundation=fetch_foundation,
                input_fn=answers,
                output_fn=outputs.append,
            )

    preview = "\n".join(outputs)
    assert "This update will overwrite" in preview
    assert "This update will delete" in preview
    assert "kept, with Dex's new version saved beside them as .dex-new" in preview
    assert "  .claude/hooks/session-start.sh → .claude/hooks/session-start.sh.dex-new" in preview
    assert "unsupported migrator mode" not in preview
    delivery = next(
        json.loads(line)
        for line in outputs
        if line.startswith("{") and '"writes"' in line
    )
    deletes = [
        item["path"]
        for item in delivery["writes"]
        if isinstance(item, dict)
        and item.get("action") == "delete"
        and isinstance(item.get("path"), str)
    ]
    overwrites = [
        item["path"]
        for item in delivery["writes"]
        if isinstance(item, dict)
        and item.get("action") == "write"
        and isinstance(item.get("path"), str)
        and isinstance(item.get("current"), dict)
        and item["current"].get("exists") is True
    ]
    write_paths = [
        item["path"]
        for item in delivery["writes"]
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    ]
    assert ".agents/skills/anthropic-xlsx/SKILL.md" not in deletes
    assert ".claude/skills/user-keep/SKILL.md" not in deletes
    assert ".claude/hooks/session-start.sh" not in overwrites
    assert ".gitignore" not in overwrites
    assert ".claude/hooks/session-start.sh.dex-new" in write_paths
    assert files["hook"].read_bytes() == hook_bytes
    assert files["gitignore"].read_bytes() == gitignore_bytes
    assert files["agents"].read_bytes() == agents_bytes
    assert files["extra_skill"].read_bytes() == extra_bytes
    report = service.delivery_honour_report
    assert report is not None
    assert ".claude/hooks/session-start.sh" in {
        live for live, _sidecar in report.kept_with_new
    }
    assert ".gitignore" not in report.overwrites
    assert "System/.installed-files.manifest" in overwrites
    assert "System/.installed-files.manifest" in report.overwrites
    assert stale_manifest.read_bytes() == b"# stale user-side installed-files list\n"


_FOLLOW_UP_RELEASE_TAG = "dist/release/v1.97.37-3dab986"
_STALE_MANIFEST_BYTES = b"# stale user-side installed-files list from before the hop\n"


def _release_version(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in tag.split("/v", 1)[1].split("-", 1)[0].split("."))


def _post_split_v18116_vault_with_stale_bookkeeping(tmp_path: Path) -> Path:
    """A finished split already on v1.81.16 whose catalog-bound manifest is stale."""

    repo = Path(__file__).resolve().parents[2]
    vault = tmp_path / "foundation-vault"
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--no-checkout",
            str(repo),
            str(vault),
        ],
        check=True,
    )
    _git(vault, "checkout", "--quiet", "--detach", bridge.FOUNDATION.commit)
    _git(vault, "config", "user.name", "Dex Tests")
    _git(vault, "config", "user.email", "update@example.com")
    brain = vault / ".dex" / "brain.git"
    brain.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--bare",
            str(vault),
            str(brain),
        ],
        check=True,
    )
    _git(brain, "remote", "set-url", "origin", bridge.OFFICIAL_REMOTE)
    _git(brain, "update-ref", "refs/dex/installed", bridge.FOUNDATION.commit)
    _git(brain, "update-ref", "refs/remotes/upstream/release", bridge.FOUNDATION.commit)
    (vault / ".git" / "dex-vault-v2").write_text('{"role":"vault"}\n', encoding="utf-8")
    (brain / "dex-brain-v2").write_text(
        json.dumps({"role": "brain", "installed": bridge.FOUNDATION.commit}) + "\n",
        encoding="utf-8",
    )
    (vault / "System" / ".dex").mkdir(parents=True, exist_ok=True)
    (vault / "System" / ".dex" / "topology.json").write_text(
        json.dumps(
            {
                "topology": "brain-vault-split",
                "vaultGitDir": ".git",
                "brainGitDir": ".dex/brain.git",
                "installedRelease": bridge.FOUNDATION.commit,
                "environment": {"DEX_VAULT": str(vault.resolve())},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (vault / "System" / ".dex" / "migration-v2-state.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "complete",
                "phase": "P9",
                "lastCompleted": "P9",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    archive = vault / ".dex" / "pre-split-archive.git"
    archive.mkdir(exist_ok=True)
    _git(archive, "init", "--bare", "--quiet")
    (archive / "dex-pre-split-v2-archive.json").write_text("{}\n", encoding="utf-8")
    manifest = vault / "System" / ".installed-files.manifest"
    assert manifest.is_file()
    manifest.write_bytes(_STALE_MANIFEST_BYTES)
    interrupted = vault / "System" / ".dex" / "tx" / "interrupted-update"
    interrupted.mkdir(parents=True)
    (interrupted / "journal.jsonl").write_text(
        json.dumps({"event": "BEGIN"})
        + "\n"
        + json.dumps({"event": "APPLY-START"})
        + "\n",
        encoding="utf-8",
    )
    committed = vault / "System" / ".dex" / "tx" / "finished-update"
    committed.mkdir(parents=True)
    (committed / "journal.jsonl").write_text(
        json.dumps({"event": "COMMITTED"}) + "\n",
        encoding="utf-8",
    )
    rolled = vault / "System" / ".dex" / "tx" / "preview-refused"
    rolled.mkdir(parents=True)
    (rolled / "journal.jsonl").write_text(
        json.dumps({"event": "BEGIN", "payload": {"operation": "delivered-release"}})
        + "\n"
        + json.dumps({"event": "ROLLED-BACK"})
        + "\n",
        encoding="utf-8",
    )
    rewindable = vault / "System" / ".dex" / "tx" / "rewindable-update"
    rewindable.mkdir(parents=True)
    (rewindable / "journal.jsonl").write_text(
        json.dumps({"event": "BEGIN", "payload": {"operation": "delivered-release"}})
        + "\n"
        + json.dumps({"event": "COMMITTED"})
        + "\n",
        encoding="utf-8",
    )
    return vault


def test_repair_bookkeeping_rewrites_stale_manifest_and_moves_interrupted_tx(
    tmp_path: Path,
) -> None:
    vault = _post_split_v18116_vault_with_stale_bookkeeping(tmp_path)
    brain = vault / ".dex" / "brain.git"
    shipped = subprocess.run(
        ["git", "-C", str(brain), "show", f"{bridge.FOUNDATION.commit}:System/.installed-files.manifest"],
        check=True,
        capture_output=True,
    ).stdout
    assert shipped != _STALE_MANIFEST_BYTES
    outputs: list[str] = []
    result = bridge._repair_foundation_bookkeeping(
        vault,
        bridge.FOUNDATION,
        input_fn=lambda _prompt: "APPLY",
        output_fn=outputs.append,
    )
    preview_text = "\n".join(outputs)
    assert result["repair"] == "applied"
    assert "System/.installed-files.manifest" in preview_text
    assert "core/update/apply_update.py" in preview_text
    assert "core/lifecycle/filesystem.py" in preview_text
    assert "core/lifecycle/service.py" in preview_text
    assert "System/.dex/tx/interrupted-update" in preview_text
    assert "System/.dex/tx/preview-refused" in preview_text
    assert (vault / "System" / ".installed-files.manifest").read_bytes() == shipped
    patched_planner = bridge._patch_foundation_apply_update(
        subprocess.run(
            [
                "git",
                "-C",
                str(brain),
                "show",
                f"{bridge.FOUNDATION.commit}:{bridge._APPLY_UPDATE_RELATIVE}",
            ],
            check=True,
            capture_output=True,
        ).stdout
    )
    assert (vault / "core" / "update" / "apply_update.py").read_bytes() == patched_planner
    assert b"DEFAULT_MAX_ENTRIES = 2_000_000" in (
        vault / "core" / "lifecycle" / "filesystem.py"
    ).read_bytes()
    assert b"so Dex will not apply an update from a partial list" in (
        vault / "core" / "lifecycle" / "service.py"
    ).read_bytes()
    interrupted = vault / "System" / ".dex" / "tx" / "interrupted-update"
    assert not interrupted.exists()
    assert not (vault / "System" / ".dex" / "tx" / "preview-refused").exists()
    assert not (vault / "System" / ".dex" / "tx" / "finished-update").exists()
    aside_matches = list((vault / "System" / ".dex" / "tx-aside").glob("*/interrupted-update"))
    assert len(aside_matches) == 1
    assert (aside_matches[0] / "journal.jsonl").is_file()
    assert (
        vault / "System" / ".dex" / "tx" / "rewindable-update" / "journal.jsonl"
    ).is_file()
    second = bridge._repair_foundation_bookkeeping(
        vault,
        bridge.FOUNDATION,
        input_fn=lambda _prompt: pytest.fail("idempotent repair must not ask for APPLY"),
        output_fn=outputs.append,
    )
    assert second["repair"] == "already-current"


def test_repaired_v18116_vault_plans_the_real_v19737_update(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After bookkeeping repair, v1.81.16 inventory/plan and 1.97.37 delivery succeed.

    Customised CLAUDE.md, a user AGENTS.md that 1.81.16 did not ship, and a
    generated contract file that differs from 1.81.16 must stay kept. The
    1.97.37 preview must not overwrite them.
    """

    vault = _post_split_v18116_vault_with_stale_bookkeeping(tmp_path)
    claude_bytes = b"# Dave's short CLAUDE.md\nKeep this.\n"
    agents_bytes = b"# Dave's Vault\n"
    (vault / "CLAUDE.md").write_bytes(claude_bytes)
    (vault / "AGENTS.md").write_bytes(agents_bytes)
    package = vault / "package.json"
    metadata = json.loads(package.read_bytes())
    assert metadata["version"] == "1.81.16"
    metadata["name"] = "custom"
    metadata["scripts"]["meeting-sync"] = "local override"
    metadata["scripts"]["local-script"] = "echo local"
    metadata["local-key"] = True
    package.write_text(json.dumps(metadata))
    settings = vault / ".claude/settings.json"
    settings_payload = json.loads(settings.read_bytes())
    custom_hook = {"hooks": [{"type": "command", "command": "echo local"}]}
    settings_payload["hooks"]["SessionStart"].append(custom_hook)
    settings_payload["local-key"] = True
    settings.write_text(json.dumps(settings_payload))
    contract = vault / "packages" / "dex-contracts" / "dist" / "paths.contract.json"
    assert contract.is_file()
    contract_bytes = contract.read_bytes() + b"\n"
    contract.write_bytes(contract_bytes)
    with pytest.raises(Exception, match="release information|manifest"):
        with _real_v18116_lifecycle_service(tmp_path / "before") as service:
            service._service.build_inventory_and_plan(vault)
    bridge._repair_foundation_bookkeeping(
        vault,
        bridge.FOUNDATION,
        input_fn=lambda _prompt: "APPLY",
        output_fn=lambda _line: None,
    )
    repo = Path(__file__).resolve().parents[2]
    remote = tmp_path / "follow-up-remote"
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--bare",
            str(repo),
            str(remote),
        ],
        check=True,
    )
    follow_commit = _git(remote, "rev-parse", f"{_FOLLOW_UP_RELEASE_TAG}^{{commit}}")
    _git(remote, "branch", "-f", "release", follow_commit)
    # Delivery takes the highest release tag and requires ``release`` to point at
    # it. The clone carries every tag published since, so drop the later ones.
    follow_version = _release_version(_FOLLOW_UP_RELEASE_TAG)
    for tag in _git(remote, "tag", "--list", "dist/release/v*").splitlines():
        if _release_version(tag) > follow_version:
            _git(remote, "tag", "-d", tag)
    monkeypatch.setattr(bridge, "_closest_historic_release", lambda *_args, **_kwargs: None)
    with _real_v18116_lifecycle_service(tmp_path / "after", patch_keep_policy=True) as service:
        planned = service._service.build_inventory_and_plan(vault)
        assert "plan" in planned
        inventory = planned.get("inventory")
        assert isinstance(inventory, dict)
        assert inventory.get("complete") is True
        delivered = service.deliver_latest_release(
            vault,
            remote_url=str(remote),
            allow_test_transport=True,
        )
        assert delivered.get("status") == "delivered", delivered
        previewed = service.build_and_preview_delivered_release(vault, delivered["release"])
        assert previewed.get("approval_token")
        writes = previewed["preview"]["writes"]
        assert isinstance(writes, list) and writes
        write_paths = {item["path"] for item in writes if isinstance(item, dict) and isinstance(item.get("path"), str)}
        overwrites = {
            item["path"]
            for item in writes
            if isinstance(item, dict)
            and item.get("action") == "write"
            and isinstance(item.get("path"), str)
            and isinstance(item.get("current"), dict)
            and item["current"].get("exists") is True
            and not str(item.get("path", "")).endswith(".dex-new")
        }
        assert "System/.installed-files.manifest" in write_paths
        assert "package.json" in overwrites
        assert ".claude/settings.json" in overwrites
        assert "CLAUDE.md" not in overwrites
        assert "AGENTS.md" not in overwrites
        assert "packages/dex-contracts/dist/paths.contract.json" not in overwrites
        assert (vault / "CLAUDE.md").read_bytes() == claude_bytes
        assert (vault / "AGENTS.md").read_bytes() == agents_bytes
        assert contract.read_bytes() == contract_bytes
        service.execute_approved_delivered_release(vault, previewed["preview"], previewed["approval_token"])
        installed_package = json.loads(package.read_bytes())
        assert installed_package["version"] == "1.97.37"
        assert installed_package["name"] == "dex-pkm"
        assert installed_package["scripts"]["meeting-sync"] != "local override"
        assert installed_package["scripts"]["local-script"] == "echo local"
        assert installed_package["local-key"] is True
        installed_settings = json.loads(settings.read_bytes())
        assert installed_settings["local-key"] is True
        assert custom_hook in installed_settings["hooks"]["SessionStart"]
        assert any(
            "feedback_sweep.py" in hook["command"]
            for group in installed_settings["hooks"]["SessionStart"]
            for hook in group["hooks"]
        )
        assert (vault / "CLAUDE.md").read_bytes() == claude_bytes
        assert (vault / "AGENTS.md").read_bytes() == agents_bytes
