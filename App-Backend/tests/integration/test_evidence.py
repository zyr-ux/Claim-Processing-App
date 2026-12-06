from .support import call


def test_invalid_evidence_is_rejected(actors, claim_case):
    owner = actors[0]["owner"]
    _, claim, _ = claim_case
    call(
        owner,
        "POST",
        f"{claim}/evidence",
        422,
        files={"upload": ("bad.png", b"not a png")},
    )
    assert call(owner, "GET", f"{claim}/evidence") == []


def test_evidence_download_is_private(actors, claim_case, uploaded_evidence):
    owner, other = (actors[0][name] for name in ("owner", "other"))
    _, claim, _ = claim_case
    evidence, png = uploaded_evidence
    download = f"{claim}/evidence/{evidence['damage_closeup']}/download"
    assert call(owner, "GET", download) == png
    call(other, "GET", download, 404)
