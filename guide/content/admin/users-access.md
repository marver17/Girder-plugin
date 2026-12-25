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

1. Open **Admin console → Plugins → OAuth2 Login → Configure Plugin**.
2. For each provider you use, open its panel and enter the client ID and secret that the provider gave you. Copy them
   from the provider's console. Do not invent them.
3. Copy the **authorization callback URL** that the page shows, and register it in the provider's console.
4. For Keycloak, also enter the server URL and the realm. The client secret is managed in the Keycloak realm.
5. Tick **Ignore closed registration policy** only if you want the provider to create accounts while registration is
   closed.
6. Click **Save** in that provider's panel. Each provider has its own Save.

!!! warning "To verify"
    The field names and the provider panels were read from the OAuth2 web client. The page was not opened on the
    development stack for this pass. Check the callback URL format with each provider's documentation.

## You should now see

- The sign-in page shows the buttons of the providers you configured.
- The **Users** list shows the new user.
- After **Save configuration**, the BIDS Hive page shows the users you added in the launch list.
