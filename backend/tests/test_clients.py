import asyncio
from typing import Any

import httpx

from backend.app.clients import ExternalDataClient


class FakeExternalDataClient(ExternalDataClient):
    def __init__(self, payloads: dict[str, Any]) -> None:
        super().__init__()
        self.payloads = payloads

    async def _get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        for key, payload in self.payloads.items():
            if key not in url:
                continue
            if isinstance(payload, Exception):
                raise payload
            return httpx.Response(
                200,
                request=httpx.Request("GET", url),
                json=payload,
            )
        raise AssertionError(f"Unexpected URL: {url}")


def test_fetch_gene_reads_uniprot_chembl_cross_reference() -> None:
    client = FakeExternalDataClient(
        {
            "uniprotkb/search": {
                "results": [
                    {
                        "primaryAccession": "P01106",
                        "proteinDescription": {
                            "recommendedName": {
                                "fullName": {"value": "Myc proto-oncogene protein"}
                            }
                        },
                        "comments": [],
                        "sequence": {"length": 454},
                        "uniProtKBCrossReferences": [
                            {"database": "ChEMBL", "id": "CHEMBL1250348"}
                        ],
                    }
                ]
            }
        }
    )
    gene = asyncio.run(client.fetch_gene("MYC"))
    assert gene.uniprotId == "P01106"
    assert gene.chemblTargetId == "CHEMBL1250348"


def test_chembl_target_search_fallback() -> None:
    target = {
        "target_chembl_id": "CHEMBL1250348",
        "pref_name": "Myc proto-oncogene protein",
        "target_type": "SINGLE PROTEIN",
        "target_components": [{"accession": "P01106"}],
    }
    client = FakeExternalDataClient(
        {
            "target.json": RuntimeError("HTTP 500"),
            "target/search.json": {"targets": [target]},
            "activity.json": {"activities": []},
        }
    )
    candidates, provenance = asyncio.run(
        client.fetch_chembl_candidates("P01106")
    )
    assert candidates == []
    assert provenance["target_chembl_id"] == "CHEMBL1250348"
