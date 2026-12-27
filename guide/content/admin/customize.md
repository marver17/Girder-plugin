# Customize the instance

**You need:** an admin account. No code, no restart: the changes take effect when you save and reload the page.

You can change the name of the instance, its contact address, the privacy link, the banner color, the front page, and
the BIDS Hive banner and landing collection.
Everything here is stored as a setting. The example values below are for DIADEMA; replace them with your own. Use only
text you trust: see the warning in [step 2](#2-front-page-homepage-plugin).

!!! info "What you cannot customize"
    Tool names, parameters and results, BIDS names, the status colors (running, error, done), the interface language and
    its labels, the palette and fonts, and the login background (an axial slice of the MNI152 2009c template,
    © McConnell Brain Imaging Centre). The list of tools is in [Workers](workers.md).

## 1. Name, contact, privacy and banner (Server configuration)

Anyone can read these four values, also before login. They appear in the interface, on the login page and in
messages about errors.

1. Open **Admin console → Server configuration**.
2. In the section **Instance Branding**, fill in:

    | Field | What to enter | Example (DIADEMA) |
    |---|---|---|
    | Brand Name | The name of the instance | `DIADEMA` |
    | Contact email address | Where users write for support | `SUPPORT_ADDRESS` |
    | Privacy Notice Link | A link to your privacy notice | `PRIVACY_PAGE_URL` |
    | Banner Color | The color of the banner, as a hex color | `#3F3B3B` (default) |

    The contact address and the privacy link cannot be empty: Girder refuses an empty value. To go back to the
    default, click **Restore default** next to the field.

    The contact address matters for login. In the new app, the login page has **Create an account** (only when
    registration is not closed) and **Forgot your password?**. For now both open a page that asks users to contact the
    administrator at the contact address. Set it before you invite users.

3. Scroll down and click **Save**.
4. Reload the page (F5).

You should now see the new brand name in the interface. The banner color and the other links are shown where the
interface uses them (To verify on your instance).

!!! tip "Use the banner color for an environment label"
    A color different from the default helps users see that they are on a test instance. Do not use red or green for
    anything else: those colors already mean job states.

## 2. Front page (Homepage plugin)

The front page is the first page of the instance, shown before the user opens the data. The **Homepage** plugin is
installed with the suite. It has five settings.

1. Open **Admin console → Plugins → Homepage**.
2. Fill in the fields of the section **Instance Branding**:

    | Field | Shown as | Example (DIADEMA) |
    |---|---|---|
    | Header | The large title | `DIADEMA` |
    | Subheader | The line under the title | `Data management for brain MRI` |
    | Welcome Text | A text block (Markdown) under the subheader | see below |
    | Logo | An image at the top of the page | see below |

    Leave a field empty to show the default: the header shows `Girder`, the subheader `Data management platform` and
    the welcome text `Welcome to Girder!`.

3. Write the **Welcome Text** in Markdown. Use the **Write** and **Preview** tabs to check it. For example:

        Welcome to DIADEMA. Read the [data policy](POLICY_URL) before you upload data.

        To cite the platform, use: YOUR_CITATION

    Replace `POLICY_URL` with the address of your policy page, and `YOUR_CITATION` with your citation text.
    Use normal links (`[text](https://...)`) to your site and to the protocol page. Use `https` links.

4. **Logo**. Use the **Customize** page of the new app (`/app/#/admin/customize`). Choose a `png` or `jpeg` file of at
   most 200 KB. The preview shows the new logo. To remove it, click **Remove logo**. The file is stored in the folder
   `Logo` of the Homepage plugin.

    !!! warning "To verify"
        The logo steps for the new app are not yet checked on the stack, and the new app is not released. Check whether
        a separate save is needed.

    Until the new app is released, use the classic interface: click **Browse or drop a file here**, choose a `png`,
    `jpeg`, `jpg` or `gif` file of at most 10 MB, and click **Start Upload**. To go back to the default logo, click
    **Use default**.

    In the classic interface the logo must be **public**. The file is stored in the folder `Logo`, inside the collection
    `Homepage Assets`. That collection is private; only the folders that the plugin creates, such as `Logo`, are public.
    If you choose a private file, the save fails with *Logo must be publicly readable*.

5. Click **Save**. The message *Settings saved.* appears.
6. Open the front page in a private window, or log out, and check the result.

You should now see your header, subheader, welcome text and logo on the front page.

!!! note "Defaults before you customize"
    After the Homepage plugin is installed, the first page of the classic interface already shows the default values.
    In the new app, the default Girder and Kitware values appear as NeuroGirder. The Kitware contact and privacy links
    are hidden, and "Powered by Girder · Kitware" is always shown. The new app sets the logo too (step 4).

### Replace the whole page with Markdown

The field at the bottom of the page, *To completely replace the homepage content (ignoring the other settings), enter
Markdown here*, replaces the whole front page. While it has text, the header, subheader, welcome text and logo are
**not shown**. Clear the field and click **Save** to show them again.

!!! warning "Markdown is shown as it is"
    The Markdown of the front page (welcome text and full page) is shown without checking it. Write it yourself, or
    paste only text you have checked. Do not paste HTML or text from people you do not know. Only admins can change these
    settings.

Images added in the Markdown editor are uploaded to a public folder that the plugin creates for them, with the same
file-type and size limits as the logo.

## 3. Banner and landing collection (BIDS Hive)

BIDS Hive keeps one setting for the whole instance, with the key `diadema.instance`. It has two parts:

- **banner**: a message for all users. `text` is plain text of at most 300 characters. `enabled` is `true` or `false`.
  `until` is the end date of the banner, or `null` for no end date. A banner that is not enabled shows no text. A
  banner whose `until` date has passed is off.
- **landingCollection**: the id of a collection that the instance opens on, or `null`. A user who cannot read that
  collection goes to the usual list instead.

`until` is an ISO 8601 date. A date alone (for example `2026-01-10`) lasts until the end of that day, in UTC. A date
without a time zone is read as UTC.

You can set the value in two ways:

- In the new app, on the **Customize** page (`/app/#/admin/customize`). This page is not released yet.
- With the REST API. Send the whole value, with both keys every time: a value with missing keys is refused. A value of
  `null` restores the default (no banner, no landing collection).

1. Send this request, with your own token in place of `YOUR_TOKEN`:

        curl -X PUT "http://localhost:8080/api/v1/system/setting" \
          -H "Girder-Token: YOUR_TOKEN" \
          --data-urlencode "key=diadema.instance" \
          --data-urlencode 'value={"banner": {"text": "DIADEMA maintenance on 2026-01-10: uploads are paused until 18:00.", "enabled": true, "until": "2026-01-10"}, "landingCollection": "COLLECTION_ID"}'

2. To hide the banner without losing its text, send the same value with `"enabled": false`.

Anyone can read the result with `GET /api/v1/bids_hive/instance`, also without login. A banner that is off returns an
empty text, so an unpublished draft is not visible to anonymous users. `landingCollection` is `null` when the caller
cannot read the collection.

!!! warning "To verify"
    The REST call above follows the validator and the route of BIDS Hive. It is not yet run on the stack, and the
    **Customize** page of the new app is not released.

## Restore the defaults

To go back to the standard front page:

1. Open **Admin console → Plugins → Homepage**.
2. Set **Header** to `Girder`, **Subheader** to `Data management platform`, and **Welcome Text** to
   `Welcome to Girder!`. Clear the Markdown fields.
3. Click **Use default** under the logo.
4. Click **Save**.

For the Server configuration, set **Brand Name** back to `Girder`, and click **Restore default** for the **Contact
email address** and the **Privacy Notice Link**. Then save. To remove the BIDS Hive banner and landing collection,
set `diadema.instance` back to `null` (section 3).

## Check the result

- Open the instance in a private window: the front page and the name in the interface show your values.
- Log in as a user: the name and the banner show the same values.

!!! warning "To verify"
    The exact places where the banner color, the contact address and the privacy link appear are to check on your
    instance. The setting values were verified through the API; the screenshots of the pages are not yet available.
