"""Sync security domains and device memberships.

Description
-----------
Security domains partition resources (devices, profiles) for access control. This example reconciles a
desired set of domains against the server — creating what is missing, updating descriptions, and
removing what is stale — while always protecting the built-in ``Default`` domain. It then reconciles a
single device's domain memberships with a read → compare → write-only-on-change pattern.

This mirrors how an external source of truth (e.g. site/tenant data) drives domain management.

Domains and resources are part of Settings > User and Access Control, so this example uses
``app.preferences.uac``. It works on VideoIPath 2024 too, where the UI still has a separate Security
app; the equivalent ``app.security.domains`` / ``app.security.resources`` methods stay available there
(deprecated on 2025+; see docs/architecture/uac-transactions.md for the mapping).

Prerequisites
-------------
- A reachable VideoIPath server (2024 or later) and credentials with security-administration access.
- A device named ``device-a`` in the inventory.

Related examples
----------------
- 06_workflows/01_full_onboarding_pipeline.py
"""

from __future__ import annotations

from videoipath_automation_tool import VideoIPathApp

SERVER_ADDRESS = "<your-videoipath-ip-or-domain>"
USERNAME = "<your-videoipath-api-user>"
PASSWORD = "<your-videoipath-api-password>"

PROTECTED_DOMAIN = "Default"
DESIRED_DOMAINS = {
    "site-a": "Devices at site A",
    "site-b": "Devices at site B",
    "site-c": "Devices at site C",
}


def main() -> None:
    # --- 1. Connect -----------------------------------------------------------
    app = VideoIPathApp(server_address=SERVER_ADDRESS, username=USERNAME, password=PASSWORD, use_https=False)
    uac = app.preferences.uac

    # --- 2. Reconcile the set of domains in one commit ------------------------
    existing = {domain.name: domain for domain in uac.domains}

    with uac.transaction() as transaction:
        for name, description in DESIRED_DOMAINS.items():
            domain = existing.get(name)
            if domain is None:
                transaction.create_domain(name, description=description)
            elif domain.description != description:
                transaction.update_domain(domain, description=description)

        # Remove stale domains (never the protected one).
        for name in set(existing) - set(DESIRED_DOMAINS) - {PROTECTED_DOMAIN}:
            transaction.delete_domain(existing[name])

        if len(transaction):
            result = transaction.commit()  # raises UacCommitError if some operations failed
            print(result)
            # > UacCommitResult(applied=3)

    # --- 3. Reconcile one device's domain memberships -------------------------
    device_id = app.inventory.find_device_id_by_label("device-a", label_search_mode="user_defined_label_only")
    assert isinstance(device_id, str)

    resource = uac.get_resource("device", device_id)  # domains == [] if it has no memberships yet
    desired = ["site-a"]

    if sorted(resource.domain_names) != desired:
        uac.set_resource_domains(resource, desired)  # names, ids or UacDomain objects
        print(f"Set {device_id} memberships to {desired}")
        # > Set device34 memberships to ['site-a']
    else:
        print("Memberships already correct.")
        # > Memberships already correct.


if __name__ == "__main__":
    main()
