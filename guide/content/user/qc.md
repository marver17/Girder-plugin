# QC review

!!! warning "Alpha feature"
    QC review (review sets) is an **alpha** feature. It is marked *QC (alpha)* in the menu, and its page is labelled
    *Alpha*. It can change in a later release.

Review sets group the results of one tool for a visual check, with a decision for each item.

- The QC block of a manifest says how to show a result for review. Admins set it in the manifest, and a changed manifest
  needs Test and Approve again ([Workers](../admin/workers.md)).
- Export of the review decisions writes to `derivatives/qc` of the dataset.

!!! warning "To verify"
    The menu label and the page label come from the web client code. Check them on the development stack.
