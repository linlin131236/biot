from __future__ import annotations

from bolt_core.sandbox_policy import SandboxCapabilities, SandboxPolicy


def test_workspace_write_fails_closed_when_any_os_boundary_is_missing():
    decision = SandboxPolicy(
        SandboxCapabilities(
            restricted_token=True,
            job_object=True,
            workspace_acl=False,
            isolated_home_temp=True,
            child_process_containment=True,
        )
    ).decide("workspace_write")

    assert decision.mode == "read_only"
    assert decision.allowed is False
    assert "workspace_acl" in decision.reason


def test_workspace_write_allowed_only_with_all_required_boundaries():
    decision = SandboxPolicy(
        SandboxCapabilities(
            restricted_token=True,
            job_object=True,
            workspace_acl=True,
            isolated_home_temp=True,
            child_process_containment=True,
        )
    ).decide("workspace_write")

    assert decision.mode == "workspace_write"
    assert decision.allowed is True


def test_full_access_requires_explicit_user_grant_even_when_boundaries_exist():
    capabilities = SandboxCapabilities(
        restricted_token=True,
        job_object=True,
        workspace_acl=True,
        isolated_home_temp=True,
        child_process_containment=True,
    )

    assert SandboxPolicy(capabilities).decide("full_access").allowed is False
    assert SandboxPolicy(capabilities).decide("full_access", explicit_full_access=True).allowed is True
