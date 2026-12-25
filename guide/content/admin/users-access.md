# Users and access

**You need:** an admin account in Girder. For OAuth2 you also need the client ID and secret from each identity provider.

Girder keeps its own accounts. The OAuth2 plugin adds sign-in through external identity providers. Administrators
decide who can run tools in the BIDS Hive settings.

## Create a user

1. Sign in as an admin and open **Admin console** from the user menu.
2. Open **Users**, then choose **Create new user**.
3. Enter the login, first name, last name, email and password. Repeat the password in **Retype password**.
4. Click **Register**.

!!! warning "Passwords"
    Let the user set the password, or choose it yourself and send it through a channel you trust. Do not write
    passwords in notes, tickets or chat.

!!! warning "To verify"
    The dialog labels above were read from the web client on the development stack. The screenshot was not captured.

## Who can run tools

Open **Admin console → Plugins → BIDS Hive → Configure Plugin**. The section **Users allowed to run, cancel and reset
the tools** holds a list of user logins.

- Add a login in the field and click **Add**, then **Save configuration**.
- An empty list means: anyone with write access to the session can run tools.
- Administrators are always allowed.

## Which panels appear

In the same page, the section **Panels and launch** sets how the BIDS Hive panel appears at each level of a dataset:

| Level | Meaning |
|---|---|
| Dataset (root with `dataset_description.json`) | The panel on the dataset folder |
| Subject (`sub-XX`) | The panel on the subject folders |
| Session (`ses-XX`) | The panel on the session folders, where tools are launched |
| Item NIfTI | The panel on each NIfTI item |

Each level takes one mode: **Open** (shown expanded), **Collapsed** (opens on click) or **Hidden**. To hide the panel
from users on session folders, choose **Hidden** for *Session* and click **Save configuration**.

## Sign-in with OAuth2

The OAuth2 plugin supports Google, GitHub, Microsoft, Keycloak, Globus, CILogon, LinkedIn, Box and Bitbucket.
Each provider has its own panel and its own **Save**.

1. Open **Admin console → Plugins → OAuth2 Login → Configure Plugin**.
2. For each provider you use, open its panel and enter the client ID and secret that the provider gave you. Copy them
   from the provider's console. Do not invent them.
3. Copy the **Authorized redirect URI** that the page shows under each provider, and register it in the provider's console.
4. Tick **Ignore closed registration policy** only if you want the provider to create accounts while registration is
   closed.
5. Click **Save** in that provider's panel.

A provider appears on the sign-in page once its panel has the values it needs. For Keycloak these are the server URL,
the realm and the client ID.

!!! warning "To verify"
    The field names and the provider panels were read from the OAuth2 web client source. The settings page was not
    opened with an admin session for this pass. Check the callback URL format with each provider's documentation.

### Keycloak

**You need:** an admin account in Girder; from the Keycloak administrator, the server address, the realm name, the
client ID and the client secret of a confidential client; and the CA that signed the Keycloak certificate.

1. Make Girder trust the CA of the Keycloak server. Set `REQUESTS_CA_BUNDLE` to the path of the CA file in the Girder
   environment, then restart Girder. Girder never skips certificate checks, so the CA is required.
2. In the Keycloak client, add the **Authorized redirect URI** shown in the Keycloak panel of the OAuth2 page to the
   valid redirect URIs. The URL has the form `<Girder address>/api/v1/oauth/keycloak/callback`.
3. Make sure each Keycloak user has a **verified** email. Girder refuses a login with an unverified email.
4. With closed registration, create the Girder account for each Keycloak user before they sign in (see the note below).
5. Open the **Keycloak** panel in **Admin console → Plugins → OAuth2 Login → Configure Plugin** and enter:
    - **Keycloak server URL (internal):** the address of Keycloak that users open in the browser, for example
      `https://keycloak.<your-domain>`. Do not add `/realms`.
    - **Keycloak provider URL (external):** leave empty.
    - **Keycloak realm:** the realm name, for example `<your-realm>`.
    - **Keycloak client ID:** the client ID, for example `<your-client-id>`.
    - **Keycloak client secret:** the secret of that client, copied from Keycloak.
6. Click **Save** in the Keycloak panel. The Keycloak button appears on the sign-in page.

!!! warning "Field labels"
    The form labels say "server URL (internal)" and "provider URL (external)", but Girder uses the server URL for the
    browser redirect and the provider URL only for calls from Girder to Keycloak. Enter the address that the browser
    uses in the server URL field, and leave the provider URL empty.

!!! warning "Who controls the accounts"
    Girder links a Keycloak user to a Girder account by **email**. Whoever administers the Keycloak realm therefore
    decides which Girder account a user gets. Girder also copies the email from Keycloak at each login, so a change
    in Keycloak changes the Girder email at the next login.

    - Create the Keycloak-linked Girder accounts as **non-admin** users.
    - Never give a Keycloak user the email address of a Girder administrator.

!!! note "Closed registration"
    With closed registration, Girder does not create accounts at the first Keycloak login. Create the Girder account
    first (**Admin console → Users**) with the **same email** as in Keycloak. The first Keycloak login then links to
    that account. Later logins link by the Keycloak user ID.

!!! warning "Missing button"
    If the Keycloak button does not appear, the plugin was installed without the `python-keycloak` package. Install
    the plugin again from a version that includes the fix in `oauth2/CHANGELOG.md`.

## You should now see

- The sign-in page shows the buttons of the providers you configured.
- A Keycloak user who signs in with the Keycloak button lands on the Girder account with the same email, not on a new
  account.
- The **Users** list shows the new user.
- After **Save configuration**, the BIDS Hive page shows the users you added in the launch list.
