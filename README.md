# Checks for pull requests

Every pull request in our repositories is checked automatically. This repository holds the shared part: the checks, the
settings of the tools, and the robot that answers on the pull request. It is public so that all our repositories can
use it. It holds no passwords, no addresses of servers and nothing about customers; keep it that way.

## What happens with a pull request

1. The checks run on the code as it would look after the merge, whatever branch the pull request goes to.
2. A problem the pull request **adds** rejects it. Problems that were there before are listed but do not count.
3. The robot writes one comment with every problem: the file, the line and how to fix it. It keeps the comment up to date.
4. When the checks are green, a second person approves. Every remark beside the code must be answered and resolved.
5. In repositories where the robot may merge, it does so now. In the others the merge button works from here on.

Two labels change this: **hold** stops the robot, and **merge when ready**, set by an administrator, lets it merge as
soon as the checks are green, without a second person. A comment that starts with **/check** makes the robot look again,
for example after the last remark is resolved.

Only an administrator merges changes to `.github/`, because the checks themselves are there.

## The checks

| Name | What it finds |
| --- | --- |
| `syntax` | Files that cannot be loaded: Python, scripts, styles, templates, JSON, YAML, TOML, SVG, shell |
| `secrets` | Passwords and keys, also in the earlier commits of the pull request |
| `lint` | Likely bugs and bad habits in Python, scripts, styles, HTML and shell, and code that is not in the common format |
| `libraries` | Libraries with known security holes, and requirements without a fixed version |
| `names` | Names and imports that do not exist |
| `security` | Code attackers could use |
| `templates` | Values that get into a page without being cleaned (the rules of Open edX) |
| `clean` | Copied blocks of ten or more lines, and functions that are too long or too branched |
| `queries` | Database queries that grow with the data |
| `texts` | Text people read that cannot be translated |
| `translations` | Texts without a Hindi, Arabic or Spanish translation, and translations that do not fit their text |
| `links` | Files, pictures and templates a page names but that do not exist |
| `outside-links` | Links to other websites that lead nowhere |
| `pictures` | Pictures that cannot be opened or are bigger than 300 KB |
| `old-migrations` | Changed or deleted migrations that servers have run already |

These run the repository's own tests, inside a throwaway Open edX or without one:

| Name | What it finds |
| --- | --- |
| `tests` | Tests that did not fail before, and that fail twice |
| `repeated-queries` | Lines that asked the database once for every row while the tests ran (run `tests` first) |
| `coverage` | New lines no test ran (run `tests` first) |

These open pages in Chrome (see "Pages in a browser"):

| Name | What it finds |
| --- | --- |
| `pages` | Pages that do not open, errors of scripts, missing files, broken pictures and links, text that is hard to read, content that does not fit the window, and confidential values in the console |
| `screenshots` | Everything that looks different. It never rejects: the report `pictures` shows each part before and after |

These need the throwaway Open edX. There is nothing in its database:

| Name | What it finds |
| --- | --- |
| `loads` | LMS or Studio that do not start, modules that do not load, and imports inside functions that lead nowhere |
| `migrations` | Changes of a model without a migration, and migrations that clash |
| `access` | Addresses a visitor, a learner or an administrator of another site can call but should not |

Two more need a MySQL as well. They take too long for every pull request, so a workflow runs them once a week:

| Name | What it finds |
| --- | --- |
| `new-site` | Migrations that stop when a new site is set up, on an empty database |
| `speed` | Pages and APIs that take long when there is much data |

A repository runs those it needs, and can add its own (below).

## Run them before you push

```bash
./local.sh ../my-repository main                 # everything, compared with the branch "main"
./local.sh ../my-repository main syntax names    # only these two
```

You need git, curl, Python 3.12 and Node 22 or newer, and Chrome for the pages. The first run installs the tools.

For the checks that need Open edX, start it first (Docker, 6 GB of memory). `CHECKS_CPUS=2` keeps it small:

```bash
platform/start.sh overhangio/openedx:22.0.2 ../my-repository
./local.sh ../my-repository main tests repeated-queries access
docker rm --force --volumes checks-platform checks-mongodb checks-mysql
```

## Settings of a repository

`.github/checks.yml`:

```yaml
checks:            # how strict each check is; "new" when a check is not listed
  syntax: all      # every problem rejects a pull request: the repository has none and must stay so
  lint: new        # only problems the pull request adds reject it
  links: report    # problems are only listed

not_ours:          # files we did not write; only the checks for secrets and pictures read them
  - "**/vendor/**"

settings:          # options of single checks
  names:
    globals: [gettext]      # names other scripts bring into a page
  links:
    elsewhere: ["wiki/**"]  # files other packages bring
```

| Check | Options |
| --- | --- |
| every check that uses Ruff, ESLint or ShellCheck | `ignore`: rules that are left out |
| `syntax` | `jinja`: files a program fills in before they are used |
| `lint` | `docstrings: false` when functions need no description; `styles`: more rules of Stylelint |
| `format` | `line_length`, `only`: the files it looks at |
| `names` | `globals` |
| `links` | `elsewhere` |
| `texts` | `skip` |
| `translations` | `gettext`: folders of `catalogs`, and the files whose texts belong there (`only`, `skip`), with `domain: djangojs` the texts of scripts; `messages`: the same for React apps (`folders`). The folders may be in another `repository`: `$NAME/locale`, where the variable `NAME` holds its place |
| `pictures` | `limit_kb` |
| `tests` | `cms`: test files that need Studio, all others run in the LMS; `here`: the folder of tests that need no Open edX (the variable `TESTS_HOME` names the environment with what they need); `only`: the test files |
| `coverage` | `of`: the packages whose lines count; `least`: how many percent of the new lines, 90 when it is not given |
| `repeated-queries` | `skip`: files that may repeat a query, such as commands that run at night |
| `access` | `folder`: where the two files below are, `tests/access` when it is not given |
| `platform` | `needs`: the apps of our other packages, each with the files that cannot run without it |

Requirements that Open edX's image lacks go into `.github/platform/requirements.txt`.

### Pages in a browser

`.github/pages.yml` names the pages that `pages` and `screenshots` open, with the pull request and without it:

```yaml
server: node scripts/preview-server.js   # runs in the repository, as long as the pages are open
address: http://127.0.0.1:8765
parts: .preview-card      # one picture of each; without this line, one of the whole page
links: false              # do not follow the links of the pages
pages:
  light: /light.html
  arabic: {path: /light.html, cookies: {language: ar}}
  phone: {path: /light.html, width: 390}
```

With `looks`, every page is opened in each of them: `looks: {light: {}, phone: {width: 390}}`.

The pages of the LMS come from the throwaway Open edX, with the people and objects of `tests/access/people.py` (below):

```yaml
server: lms
every: true          # each address of the package that shows a page, once and without a picture
people: our-package  # only when they are in another of our packages, which `platform/start.sh` got as well
pages:
  home: /
  course: "/courses/{course_id}/about"         # {course_id} is a value of scene()
  cart: {path: /shoppingcart/, as: learner}    # a visitor, learner or administrator
```

A theme is a repository with a folder `lms`; the pages use it when it is there. It is always noon, and random names are
always the same, so two versions differ only where the pull request changed something. A page that needs one of our
packages that is not there is left out (`settings: platform: needs:` in `checks.yml`).

### Who may call which address

`access` calls every address of the repository four times: as a visitor, as a learner, as an administrator of another
site and as an administrator of the site. Two files belong to it:

* `tests/access/people.py` has one function, `scene()`. It makes these people and one object for every parameter of the
  addresses. Every object has the word "Zebra" in its name: a page that shows it on another site gives away data. When
  an address looks at the data before it looks at the person, `scene()` also says what to send.
* `tests/access/open.yml` lists the addresses that are open on purpose, with the reason. An address that is open and not
  on the list rejects the pull request, and so does a line of the list nobody needs any more.

```yaml
everyone:      # without signing in
  "/shop/prices/": GET          # the prices are public
signed in:     # every account
  "/shop/my-orders/": GET       # shows only the person's own
other sites:   # administrators of other sites
to correct:    # known problems; the list must only get shorter
  "/shop/report/": POST         # does not ask who wants it
```

### A new site, and how long a page takes with much data

`new-site` runs every migration of the platform and of the package on an empty MySQL, for the LMS and then for Studio.
Afterwards `speed` fills this database: `tests/access/volume.py` has one function, `fill(scene)`, that writes thousands
of copies of the objects in `people.py`. It opens every page and API as an administrator and as a learner, with empty
caches, and names those that take more than 3 seconds or 200 queries. The settings in `checks.yml`:

```yaml
new-site: {known: [shop.0004_fill_prices]}                    # known problems; both lists must only get shorter
speed: {seconds: 3, queries: 200, known: ["/shop/report/"]}
```

Both take about fifteen minutes together, so a workflow with `on: schedule` runs them once a week. On your own computer,
start Open edX with a MySQL first: `CHECKS_MYSQL=mysql:8.4.11 platform/start.sh …`.

Libraries that are copied into a repository are listed in `.github/bundled-libraries.yml`, so that `libraries` knows
their versions:

```yaml
- {name: highcharts, version: 11.4.9, path: static/js/highcharts.js}
```

### When a rule is wrong for one line

Say so on the line, with the name of the rule and the reason: `# noqa: S608 - the names are fixed in the code`,
`# nosemgrep: view-without-access-rule - …`, `# repeated-query: …`, `// eslint-disable-line no-alert -- …` or
`/* stylelint-disable-line declaration-no-important -- … */`. The second person decides whether the reason is good
enough.

### Checks of one repository

`.github/checks/<name>.py` is a check of its own, with a title and one function:

```python
"""Prices are written by one function only."""
from checks.core import Problem

TITLE = "Prices"


def check(repo):
    for path in repo.files("*.py"):
        for number, line in enumerate(repo.read(path).splitlines(), 1):
            if "₹" in line:
                yield Problem(path, number, "price", "A currency sign.", "Use currency.py.", key=line.strip())
```

With `OF_CHANGES = True` the function is `check(repo, changes)`: it looks at the pull request itself (its new lines and
its changed and deleted files), and everything it finds is new.

With `SLOW = True` it is `check(repo, suspects)`. It runs on the version before only when it has found something, and
then `suspects` holds those problems: it needs to look for nothing else.

`.github/checks/rules.yml` holds more [Semgrep](https://semgrep.dev/docs/writing-rules/overview) rules for `security`.

## Use it in a workflow

```yaml
name: PR checks

on:
  pull_request:
    types: [opened, synchronize, reopened, edited]

permissions:
  contents: read

concurrency:
  # A new push stops the checks of the one before; a new title does not.
  group: checks-${{ github.event.pull_request.number }}-${{ github.event.action == 'edited' && !github.event.changes.base }}
  cancel-in-progress: true

jobs:
  code:
    name: Code
    if: github.event.action != 'edited' || github.event.changes.base
    runs-on: ubuntu-24.04
    steps:
      - uses: TitanEd/.github/actions/prepare@main
      - name: Syntax of every file
        if: ${{ !cancelled() }}
        uses: TitanEd/.github/actions/check@main
        with: {check: syntax}
      - uses: TitanEd/.github/actions/results@main
        if: ${{ !cancelled() }}
```

The checks that need Open edX go into a second job, after `actions/platform` has started it.

The workflow must be called `pr-checks.yml`: the robot looks for its runs. It names no branch, so it runs wherever a pull
request goes. The robot needs two more files, `merge-robot.yml` and `signal.yml`; those of this repository are the
example. GitHub always takes `merge-robot.yml` from the default branch, so a pull request cannot change its own judge.

### Code of another private repository

Some checks need two of our repositories: the pages of a theme show the data of a package. Both may be private, and the
checks of a pull request from a fork get no password. GitHub has a way without one:

1. In the repository whose code is needed: Settings → Actions → General → Access → "Accessible from repositories in the
   … organization". Workflows of our other private repositories can then download it. Nobody else can, but whoever sees
   the log of such a run sees what the checks write about that code.
2. That repository has a small action, `.github/actions/code`. A step runs it, which makes GitHub download the whole
   repository, and names the branch: `uses: TitanEd/<repository>/.github/actions/code@<release branch>`. The action puts
   the place of the code into a variable, for `others` of the step that starts Open edX.
3. Jobs that wait for this are switched off with `github.event_name == 'switched off'` in their `if`. Remove that part
   of the condition. A step that names an action GitHub may not download breaks its whole job, so the first step has to
   be done before.

## Change a check

Each file in `checks/` is one topic; `registry.py` lists them. A new rule needs an example in `tests/test_checks.py`:
one text it must find and one it must leave alone. `python -m pytest` runs the tests. The checks that need Open edX are
tried on the small package in `platform/sample` (`tests/on_the_platform.py`). A merged change works in all repositories
at once.

Tools and actions have fixed versions and checksums: `tools/requirements.in`, `tools/package.json`, `tools/install.sh`
and the actions. GitHub's Dependabot suggests newer ones every month.
