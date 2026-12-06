# Filesystem organization

Legacy skill ID: `squad/project/filesystem-organization`. This opt-in copy retains the original role restrictions.

Scripts and data: `skills/scripts_skills/squad-project-filesystem-organization/scripts/structure.py`.

Assets: `skills/assets/squad-project-filesystem-organization/assets/folder-plan.json`.

Execution: `output-folder`, timeout 60 seconds. Commands and RESULT lines are checked by the host; see the original instructions below.

## Original skill definition

---
name: Filesystem organization
description: Creates a webpage project's folders and project.json in the confirmed project folder, never touching files already there.
scripts: [scripts/structure.py]
timeout_s: 60
works_in: output-folder
---
# Filesystem organization

## How it works
The project folder is chosen and confirmed by the user in the `choose_project_folder` window, which checks the
path and the write permission before the folder is created. This skill then lays out the project inside it,
following `assets/folder-plan.json`:

```
project.json    name, folder, created, and the folder plan
content/        a snapshot copy of the content the page is built from (or the starter content)
design/         the chosen profile, the content model, the design specification, previews
site/           the finished page: index.html, css/, js/, images/
```

- `create_structure(name)`:
  - **The name** is optional. Left empty, it is made from the folder's name: `MyWebApp` becomes `my-web-app`.
    A given name must be 1 to 40 lower-case letters, digits and hyphens.
  - **It refuses** a folder whose `project.json` names another project, a folder of more than 2,000 files or
    200 MB (later steps copy the project), a folder where nothing can be written (a temporary folder is made and
    removed to check), and a file with the name of a planned folder.
  - **It never changes, moves or deletes** a file that was already in the folder, and says which items it left
    as they were.
  - **It is idempotent:** run again for the same project, it finds every folder already there and keeps
    `project.json`.
  - **PASS:** after creating, it checks that every planned folder and `project.json` really exist, and lists them.
  - **BLOCKED:** the reason, with what would be right.

## For the agent
Run create_structure with no arguments once the project folder is chosen. Report the RESULT line exactly as
printed. If it is BLOCKED, reply BLOCKED with that line.
