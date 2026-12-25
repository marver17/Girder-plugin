# Cohort and sessions

**You need:** read access to a BIDS dataset in Girder.

Two search tools exist, and they do different jobs:

- **Quick search** (the search box at the top of every page) is the global Girder search. It finds folders and items by
  name across everything you can read. The cohort page says so under its title: *"Quick search" at the top searches all
  of Girder. To filter this table, use the fields below.*
- **Cohort** (BIDS Hive, *BIDS Hive – cohort*) filters sessions with the fields of its own page. Use it to select the
  sessions for a batch.

## Filter a cohort

1. Open **Cohort**.
2. Choose the **Dataset**, or keep **All readable datasets**.
3. Fill the filters. Lists are comma separated, for example `01,02`:
    - **Subjects** and **Sessions** (labels, with or without `sub-` and `ses-`),
    - **Datatype** and **Suffix** (for example `T1w,FLAIR`),
    - **Sex**, **Group** and **Handedness**,
    - one **status** field per tool (for example *MRIQC status*): any, none, queued, running, completed, error or cancelled,
    - **Numeric ranges**, in a section that opens on click.
4. Read the count above the list. Click **Reset filters** to start over.
5. Enter a **Cohort name** and click **Save cohort**. Saved cohorts appear under **Saved cohorts**.

Do not put patient data in a cohort name.

In a dataset without sessions (`sub-01/anat/...`) the images of a subject have an empty session and show the status of
the subject folder, and the session count includes these subjects. The **ses** column shows *—*, and the count
reads, for example, *2 images · 2 sessions or subjects*.

![Cohort page filtered on a dataset without sessions](../img/user-cohort-sessionless.jpg)

*A synthetic dataset with two subjects and no sessions.*

!!! warning "To verify"
    Saving a cohort and the **Saved cohorts** list were not tried for this pass.

## Sessions in a dataset

Open a session folder (`ses-XX`). The **BIDS Hive** panel shows the status of each tool on that session, and the
**Logs** command shows the log of the last run of each tool ([Results and derivatives](results.md)). The panel is
open, collapsed or hidden according to the admin setting *Panels and launch*. If you cannot see the panel, ask an
admin ([Users and access](../admin/users-access.md)).

## You should now see

- The sessions that match the filters, with the count above the list.
- The saved cohort under **Saved cohorts**.
