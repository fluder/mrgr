# Tech debt you can see

Not every flaw is worth stopping for. When code works but isn't how you'd want it, you can write the problem down where it lives, as a `TODO` or `FIXME` comment, and keep going. mrgr collects those comments into one list, so they don't disappear in the codebase.

## How it fits your day

On your phone, you're reading the change an agent just landed for the invoice export. It works, but the validation is copied from signup instead of shared. You open the editor's context menu on that line, choose **Add tech debt** and type *"duplicated validation, share with signup"*. mrgr writes it into the file as a `TODO` comment. On Friday you open **Tech debt**, filter by `invoice`, and ask an agent to fix the items you picked.

## The list

In the branch selector (in Code or Review), choose **Tech debt**. mrgr scans the project for `TODO` and `FIXME` comments and lists them with their file, line and text.

- **Filter** narrows the list; **Rescan** picks up changes made since.
- Tap an item to open the code at that line.
- **Edit tech debt** changes the comment's text; **Remove tech debt** deletes the comment from the file.

## Adding an item

In the editor's context menu, choose **Add tech debt**: give the **Line** (`0` = the whole file) and a **Description**. mrgr inserts a comment in the file's own comment style, for example:

```python
# TODO: duplicated validation, share with signup
```

The comment is plain text in your code, so it stays visible with or without mrgr, and agents working on that file see it too.

## On a phone

The list, filter, editing and removing work on a phone the same way as on a desktop.

## Limitations and roadmap

- Only `TODO` and `FIXME` are recognised; `HACK`, `XXX` and custom markers are not.
- No author, age or origin per item, and no limits on how much debt may pile up.
- Planned: taking a change in Review "with debt" (recording the problem instead of sending the change back), debt records linked to the change they came from, and handing a selection of items to an agent in one step.
