"""Decide whether a Revelation record really speaks for a Metaplex agent. Pure bytes in, answer out.

Anyone can register a record that names any asset, so a record alone proves nothing. It counts only when its
`authority` is the asset's own signer. That address has no key: it signs only through MPL Core's `execute`,
which Core allows for the asset's current owner and for execution delegates the owner approved.
"""
from dataclasses import dataclass

from solders.pubkey import Pubkey

CORE = Pubkey.from_string("CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d")
IDENTITY = Pubkey.from_string("1DREGFgysWYxLnRnKQnwrxnJQeSMk2HmGaC6whw2B2p")
ASSET_V1 = 1


def asset_signer(asset: Pubkey) -> Pubkey:
    return Pubkey.find_program_address([b"mpl-core-execute", bytes(asset)], CORE)[0]


def identity_record(asset: Pubkey) -> Pubkey:
    return Pubkey.find_program_address([b"agent_identity", bytes(asset)], IDENTITY)[0]


@dataclass(frozen=True)
class Answer:
    linked: bool
    reason: str
    owner: str | None = None        # who holds the NFT now, and so controls the record


def resolve(record: dict, asset_program: str, asset_data: bytes, identity_program: str, identity_data: bytes) -> Answer:
    """`record` is a decoded Agent account that the caller has checked belongs to the Revelation program."""
    asset = Pubkey.from_string(record["asset"])
    if asset_program != str(CORE) or len(asset_data) < 33 or asset_data[0] != ASSET_V1:
        return Answer(False, "the asset is not an MPL Core asset")
    if identity_program != str(IDENTITY) or len(identity_data) < 40 or identity_data[0] not in (1, 2) \
            or identity_data[8:40] != bytes(asset):
        return Answer(False, "the asset is not a registered Metaplex agent")
    if record["authority"] != str(asset_signer(asset)):
        return Answer(False, "the record was not made by the asset")
    return Answer(True, "linked", str(Pubkey(asset_data[1:33])))
