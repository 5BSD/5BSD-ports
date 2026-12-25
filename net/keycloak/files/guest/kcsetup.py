"""Write the JSON that creates a tenant, an agent or a customer's sign-in
system in Keycloak.  One template for every tenant: all differences are arguments.

  kcsetup.py tenant NAME PREFIX BUNDLE_URL GATEWAY_SPIFFE_ID BASE_URL PASSWORDS
  kcsetup.py broker TENANT ISSUER PASSWORDS
  kcsetup.py agent CLIENT_ID SPIFFE_ID
  kcsetup.py customer REALM TENANT BASE_URL PASSWORDS

PREFIX is a trust domain, or a trust domain and a path.  PASSWORDS is a JSON file of generated secrets.  "customer" is a STAND-IN for
the customer's Okta or Entra; it speaks real OpenID Connect.
"""
import json, sys

REDIRECT = "http://127.0.0.1:18080/callback"


def federated(client_id, spiffe_id, **more):
    """A client that proves itself with a JWT-SVID; Keycloak stores no secret for it."""
    return {"clientId": client_id, "enabled": True, "protocol": "openid-connect", "publicClient": False,
            "clientAuthenticatorType": "federated-jwt", "standardFlowEnabled": False,
            "implicitFlowEnabled": False, "directAccessGrantsEnabled": False, "fullScopeAllowed": False,
            **more, "attributes": {"jwt.credential.issuer": "spiffe", "jwt.credential.sub": spiffe_id,
                                   **more.get("attributes", {})}}


def person(name, pw, **more):
    return {"username": name, "enabled": True, "email": name + "@customer.test", "emailVerified": True,
            "firstName": name.capitalize(), "lastName": "Test",
            "credentials": [{"type": "password", "value": pw, "temporary": False}], **more}


def tenant(name, prefix, bundle, gateway_id, base, pwfile):
    pw = json.load(open(pwfile))
    return {
        "realm": name, "enabled": True, "sslRequired": "external", "scimApiEnabled": True,
        "eventsEnabled": True,
        "enabledEventTypes": ["CLIENT_LOGIN", "TOKEN_EXCHANGE", "TOKEN_EXCHANGE_ERROR"],
        "adminPermissionsEnabled": True, "accessTokenLifespan": 60,
        "roles": {"realm": [{"name": "agent"}], "client": {"demo-api": [{"name": "use"}]}},
        "groups": [{"name": "agent-users", "clientRoles": {"demo-api": ["use"]}}],
        "identityProviders": [{"alias": "spiffe", "providerId": "spiffe", "enabled": True,
                               "config": {"trustDomain": "spiffe://" + prefix.split("/")[0], "bundleEndpoint": bundle}}],
        "clients": [
            federated("demo-api", gateway_id),
            {"clientId": "launcher", "enabled": True, "protocol": "openid-connect", "publicClient": True,
             "standardFlowEnabled": True, "directAccessGrantsEnabled": False, "implicitFlowEnabled": False,
             "consentRequired": True, "fullScopeAllowed": False, "redirectUris": [REDIRECT],
             "attributes": {"pkce.code.challenge.method": "S256"}},
            {"clientId": "scim-provisioner", "enabled": True, "protocol": "openid-connect", "publicClient": False,
             "secret": pw["scim"], "serviceAccountsEnabled": True, "standardFlowEnabled": False,
             "directAccessGrantsEnabled": False, "fullScopeAllowed": False,
             "protocolMappers": [{"name": "scim-audience", "protocol": "openid-connect",
                                  "protocolMapper": "oidc-audience-mapper",
                                  "config": {"included.custom.audience": f"{base}/realms/{name}/scim/v2",
                                             "access.token.claim": "true"}}]}],
        "clientScopeMappings": {"realm-management": [{"client": "scim-provisioner", "roles": ["manage-users"]}]},
        "users": [
            person("alice", pw["alice"], groups=["/agent-users"]),
            # bob may use the API himself, but agents may not act for him.
            person("bob", pw["bob"], clientRoles={"demo-api": ["use"]}),
            {"username": "service-account-scim-provisioner", "enabled": True,
             "serviceAccountClientId": "scim-provisioner", "clientRoles": {"realm-management": ["manage-users"]}}]}


def broker(tenant_name, issuer, pwfile):
    """The customer's system as an identity provider: with Okta or Entra the
    issuer, the addresses and the claim that carries the groups change."""
    c = issuer + "/protocol/openid-connect"
    return [{"alias": "corp", "providerId": "oidc", "enabled": True, "trustEmail": True,
             "config": {"issuer": issuer, "authorizationUrl": c + "/auth", "tokenUrl": c + "/token",
                        "jwksUrl": c + "/certs", "useJwksUrl": "true", "validateSignature": "true",
                        "disableUserInfo": "true", "clientId": "keycloak-" + tenant_name,
                        "clientSecret": json.load(open(pwfile))["broker"], "clientAuthMethod": "client_secret_basic",
                        "defaultScope": "openid profile email", "syncMode": "FORCE",
                        "pkceEnabled": "true", "pkceMethod": "S256"}},
            {"name": "ai-users-are-agent-users", "identityProviderAlias": "corp",
             "identityProviderMapper": "oidc-advanced-group-idp-mapper",
             "config": {"syncMode": "FORCE", "are.claim.values.regex": "false", "group": "/agent-users",
                        "claims": json.dumps([{"key": "groups", "value": "ai-users"}])}}]


def customer(name, tenant_name, base, pwfile):
    pw = json.load(open(pwfile))
    back = f"{base}/realms/{tenant_name}"
    return {"realm": name, "enabled": True, "displayName": "STAND-IN for a customer's Okta or Entra",
            "groups": [{"name": "ai-users"}],
            "clients": [{"clientId": "keycloak-" + tenant_name, "enabled": True, "protocol": "openid-connect",
                         "publicClient": False, "secret": pw["broker"], "standardFlowEnabled": True,
                         "directAccessGrantsEnabled": False, "redirectUris": [back + "/broker/corp/endpoint"],
                         "attributes": {"backchannel.logout.session.required": "true",
                                        "backchannel.logout.url": back + "/protocol/openid-connect/logout/backchannel-logout"},
                         "protocolMappers": [{"name": "groups", "protocol": "openid-connect",
                                              "protocolMapper": "oidc-group-membership-mapper",
                                              "config": {"claim.name": "groups", "full.path": "false",
                                                         "id.token.claim": "true", "access.token.claim": "true"}}]}],
            "users": [person("carol", pw["carol"], groups=["/ai-users"]), person("dave", pw["dave"])]}


def agent(client_id, spiffe_id):
    """One client for an agent, made once.  Keycloak matches the whole SPIFFE ID, so this is the fixed
    one; the sessions of the agent are not known here."""
    return federated(client_id, spiffe_id, serviceAccountsEnabled=True,
                     defaultClientScopes=["basic", "roles", "demo-api-access"], optionalClientScopes=[],
                     attributes={"standard.token.exchange.enabled": "true"})


if __name__ == "__main__":
    try: out = {"tenant": tenant, "broker": broker, "agent": agent, "customer": customer}[sys.argv[1]](*sys.argv[2:])
    except (IndexError, KeyError, TypeError): sys.exit(__doc__)
    json.dump(out, sys.stdout, indent=1)
