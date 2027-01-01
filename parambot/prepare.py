"""Checking rule sets against the live templates.

Every run, before touching any article, each rule set is checked against its
template on the wiki: the template must exist and have a list of accepted
parameters the bot can read (a wrapper template's comes from the template it
wraps), and its table must watch the category the template really uses.
Anything wrong goes on the report.  Each usable rule set becomes a
TemplateRules, which is what the fixer applies.

Inactive rule sets are checked the same way; the caller decides not to use
them.

Shared rules are for every template whose unknown-parameter check uses a
setting such as mapframe_args=y, directly or through a template it wraps.
They're matched to templates here, where the settings are known.
"""

import dataclasses
import itertools
import logging
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field

from . import messages as msg
from .fixer import TemplateRules
from .report import Report
from .rules import NUMBER, REAL_HASH_ENTITY, Rule, RuleSet
from .templatescan import (
    UNKNOWN_CHECK_MODULE,
    KnownParams,
    WrappedParams,
    Wrapper,
    categories_in,
    known_params,
    listed_names,
    map_list_pages,
    map_params,
    wrapper_call,
)
from .wiki import Wiki, WikiPage
from .wikitext import default_unknown_category, normalize_template_name

log = logging.getLogger('parambot')

TEMPLATE_NAMESPACE = 10
MAX_WRAPPERS = 5   # a wrapper of a wrapper of ...: any more is surely a loop


@dataclass
class Prepared:
    ready: list[TemplateRules] = field(default_factory=list)
    # Templates whose table watches a category the template doesn't use.
    # The report already says so, so an empty category needn't be mentioned.
    wrong_category: set[str] = field(default_factory=set)
    # Rule sets named after a redirect: {name: the template it redirects to}.
    redirected: dict[str, str] = field(default_factory=dict)


@dataclass
class _Found:
    """A rule set whose template exists and lists the parameters it accepts."""

    ruleset: RuleSet
    page: WikiPage          # the template, after any redirect
    names: set[str]         # what articles may call it
    known: KnownParams


def prepare(wiki: Wiki, rulesets: Iterable[RuleSet], report: Report,
            shared: Iterable[RuleSet] = (), *, listed: Collection[str] = (),
            only: Collection[str] | None = None) -> Prepared:
    """Check rule sets against their templates, and make them ready to use,
    with the active shared rules that apply to each.  Those are also used for
    templates with no rules page, which are searched for: not the ones in
    listed, whose rules page may be broken or not approved yet, and, if only
    is given, just the ones in it."""
    rulesets, shared = list(rulesets), list(shared)
    prepared = _prepare_listed(wiki, rulesets, shared, report)
    in_use = [ruleset for ruleset in shared if ruleset.active]
    if in_use:
        taken = {ruleset.template for ruleset in rulesets} | set(listed)
        taken |= set(prepared.redirected.values())
        _add_shared_only(wiki, in_use, prepared, report, taken, only)
    for ruleset in shared:
        _check_shared(ruleset, prepared.ready, report)
    return prepared


def _add_shared_only(wiki: Wiki, shared: list[RuleSet], prepared: Prepared, report: Report,
                     taken: set[str], only: Collection[str] | None) -> None:
    """Add the templates that shared rules apply to but that have no rules
    page, with no rules of their own."""
    names: set[str] = set()
    for ruleset in shared:
        try:
            titles = wiki.templates_with_setting(ruleset.setting)
        except Exception as error:
            log.warning('Could not search for templates using %s: %s', ruleset.setting, error)
            report.notes.append(msg.shared_search_failed(ruleset.setting))
            continue
        names |= {normalize_template_name(title) for title in titles}
    names -= taken
    if only is not None:
        names &= set(only)
    if not names:
        return
    # Their own problems, such as a parameter list the bot can't read, aren't
    # for the report: nobody has asked for rules for them.
    unreported = Report()
    rulesets = [RuleSet(name, default_unknown_category(name)) for name in sorted(names)]
    found = _prepare_listed(wiki, rulesets, shared, unreported, own_category=False)
    # A template may be listed under a redirect to it, so look at all its names.
    added = [target for target in found.ready if target.shared and not target.names & taken]
    for ruleset in shared:
        its_own = [target.template for target in added if ruleset in target.shared]
        if its_own:
            report.notes.append(msg.shared_only(ruleset.template, its_own))
    prepared.ready += added
    # A category that doesn't exist isn't worth a note, either.
    prepared.wrong_category |= {target.template for target in added}


def _check_shared(shared: RuleSet, ready: list[TemplateRules], report: Report) -> None:
    """Report what's wrong with shared rules, once, rather than for each of
    the templates they're for."""
    targets = [target for target in ready
               if target.rules.active and target.known is not None
               and shared.setting in target.known.settings]
    if not targets:
        report.notes.append(msg.shared_unused(shared.template, shared.setting))
        return
    waiting_rules: set[str] = set()
    waiting: list[str] = []
    refused: dict[str, list[str]] = {}   # {old name: templates that don't accept the new one}
    for target in targets:
        known = target.known
        assert known is not None
        accepted = {name for name in (*shared.renames, *shared.removes) if name in known}
        listed = known.listed() if shared.patterns else set()
        accepted |= {rule.old for rule in shared.patterns
                     if _covered(rule, shared, known, listed)}
        if accepted:
            waiting_rules |= accepted
            waiting.append(target.template)
        for rule in shared.renames.values():
            # While a template accepts the old name, it may well not accept
            # the new one yet.
            if rule.new is not None and rule.old not in known and rule.new not in known:
                refused.setdefault(rule.old, []).append(target.template)
    if waiting:
        report.notes.append(msg.shared_waiting(shared.template, len(waiting_rules),
                                               waiting, len(targets)))
    for old, templates in refused.items():
        new = shared.renames[old].new
        assert new is not None
        report.problems.append(
            msg.shared_target_not_accepted(shared.template, old, new, templates))


def _covered(rule: Rule, ruleset: RuleSet, known: KnownParams, listed: set[str]) -> list[str]:
    """The names a "#" rule covers that the template still accepts, such as
    nationalcaps1 to nationalcaps7 for nationalcaps#.  Names with an exact
    rule of their own are that rule's.  Names the template accepts through its
    own patterns, such as national_?years[1-9], can't be listed, so the
    numbers a rule's "#" can stand for are tried as well."""
    assert rule.pattern is not None
    candidates = {name for name in listed if rule.pattern.fullmatch(name)}
    candidates |= set(_numbered(rule.old))
    return sorted((name for name in candidates if name in known
                   and name not in ruleset.renames and name not in ruleset.removes),
                  key=_natural)


def _prepare_listed(wiki: Wiki, rulesets: list[RuleSet], shared: list[RuleSet], report: Report,
                    *, own_category: bool = True) -> Prepared:
    """prepare, for rule sets that each name their template.  Without
    own_category, each watches whichever category its template uses."""
    pages = [wiki.page(ruleset.template, ns=TEMPLATE_NAMESPACE) for ruleset in rulesets]
    loaded = {page.title(): page for page in wiki.load(pages)}
    prepared = Prepared()
    templates = [(ruleset, template) for ruleset, page in zip(rulesets, pages, strict=True)
                 if (template := _template_for(ruleset, loaded.get(page.title(), page), report,
                                               prepared)) is not None]
    found: list[_Found] = []
    params = template_params(wiki, [template for _, template in templates],
                             module_map_params(wiki) if templates else None)
    for (ruleset, template), (known, passed_to) in zip(templates, params, strict=True):
        if known is None:
            # Without the list, a backwards rule (image_size → imagesize) would
            # break every page it touched, so don't guess.
            report.problems.append(msg.no_parameter_list(ruleset.template, passed_to))
            continue
        if known.unsure:
            report.problems.append(msg.kept_only_sometimes(ruleset.template, sorted(known.unsure)))
            continue
        if known.unread_settings:
            report.problems.append(msg.map_params_unread(ruleset.template,
                                                         sorted(known.unread_settings)))
            continue
        names = {ruleset.template}
        if ruleset.template in prepared.redirected:
            names.add(prepared.redirected[ruleset.template])
        found.append(_Found(ruleset, template, names, known))
    # Redirects and categories for all the templates at once: a request
    # for each of them gets the bot rate-limited once there are dozens.
    redirects = wiki.redirects(list(dict.fromkeys(f.page.title() for f in found)),
                               TEMPLATE_NAMESPACE)
    categories = template_categories(wiki, [f.known for f in found])
    for f, found_categories in zip(found, categories, strict=True):
        if not own_category and found_categories:
            f.ruleset.category = found_categories[0]
        f.names |= {normalize_template_name(title) for title in redirects.get(f.page.title(), ())}
        prepared.ready.append(dataclasses.replace(
            _check(f, found_categories, report, prepared),
            shared=tuple(s for s in shared if s.active and s.setting in f.known.settings)))
    prepared.ready = _one_per_template(prepared.ready, prepared.redirected, report)
    return prepared


def _template_for(ruleset: RuleSet, page: WikiPage, report: Report,
                  prepared: Prepared) -> WikiPage | None:
    """The template a rule set is for, after any redirect, or None if it
    doesn't exist.  That's only a problem for active rules: inactive ones
    for a template that's gone, such as one deleted after its parameters
    were cleaned up, are simply inactive, and the report lists them so."""
    if not page.exists():
        if ruleset.active:
            report.problems.append(msg.template_missing(ruleset.template))
        return None
    if page.isRedirectPage():
        page = page.getRedirectTarget()
        prepared.redirected[ruleset.template] = normalize_template_name(page.title(with_ns=False))
    return page


def _check(found: _Found, categories: list[str] | None, report: Report,
           prepared: Prepared) -> TemplateRules:
    """Report what's wrong with a usable rule set, and make it ready to use."""
    ruleset, known = found.ruleset, found.known
    template = ruleset.template
    problem = category_problem(ruleset, categories)
    if problem:
        report.problems.append(problem)
        prepared.wrong_category.add(template)
    # Rules for names the template still accepts wait for it to drop them,
    # unless only a setting like mapframe_args=y makes the check accept them.
    waiting: list[str] = []
    waiting_rules = 0
    not_needed: dict[str, list[str]] = {}   # {setting: names}
    for name in (*ruleset.renames, *ruleset.removes):
        if name in known:
            setting = known.added_by(name)
            if setting:
                not_needed.setdefault(setting, []).append(name)
            else:
                waiting.append(name)
                waiting_rules += 1
    # A "#" rule waits for each name it covers that the template still accepts.
    listed = known.listed() if ruleset.patterns else set()
    waiting_shown: list[str | tuple[str, str]] = list(waiting)
    for rule in ruleset.patterns:
        covered = [name for name in _covered(rule, ruleset, known, listed)
                   if not known.added_by(name)]
        if covered:
            waiting += covered
            waiting_shown += _runs(covered)
            waiting_rules += 1
    if waiting:
        from_patterns = len(waiting) != waiting_rules
        report.notes.append(msg.rules_waiting(template, waiting_shown,
                                              waiting_rules if from_patterns else None))
    for setting, names in not_needed.items():
        report.notes.append(msg.rules_not_needed(template, names, setting))
    for rule in ruleset.renames.values():
        if rule.new is not None and rule.new not in known:
            report.problems.append(msg.target_not_accepted(template, rule.old, rule.new))
    return TemplateRules(ruleset, frozenset(found.names), known)


def _natural(name: str) -> list[str | int]:
    """A sort key that puts nationalcaps2 before nationalcaps10."""
    return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', name)]


# The numbers to try for a rule's "#", so that a name accepted by one of the
# template's patterns is found: none, then 1 up to this, fewer for two or more.
_TRY_NUMBERS = {1: 100, 2: 30}
_TRY_NUMBERS_MORE = 9


def _numbered(old: str) -> Iterator[str]:
    """The names a "#" rule's old name, as written, stands for, with the
    numbers in _TRY_NUMBERS: nationalyears#: nationalyears, nationalyears1 ..."""
    # The entity for a real "#" has a "#" in it, so it's put aside first.
    parts = [part.replace('\0', '#')
             for part in old.replace(REAL_HASH_ENTITY, '\0').split(NUMBER)]
    highest = _TRY_NUMBERS.get(len(parts) - 1, _TRY_NUMBERS_MORE)
    numbers = ['', *map(str, range(1, highest + 1))]
    for chosen in itertools.product(numbers, repeat=len(parts) - 1):
        yield parts[0] + ''.join(n + part for n, part in zip(chosen, parts[1:], strict=True))


def _runs(names: list[str]) -> list[str | tuple[str, str]]:
    """names, in order, with each run of consecutive numbers as (first,
    last): nationalyears1 ... nationalyears7 as ("nationalyears1",
    "nationalyears7")."""
    out: list[str | tuple[str, str]] = []
    run: list[tuple[str, int, str, str]] = []   # (before, number, after, name)

    def close() -> None:
        if len(run) > 2:
            out.append((run[0][3], run[-1][3]))
        else:
            out.extend(name for *_, name in run)
        run.clear()
    for name in names:
        m = re.fullmatch(r'(\D*)(\d+)(\D*)', name)
        if m is None:
            close()
            out.append(name)
            continue
        before, number, after = m.group(1), int(m.group(2)), m.group(3)
        if run and not (run[-1][0] == before and run[-1][2] == after
                        and run[-1][1] + 1 == number):
            close()
        run.append((before, number, after, name))
    close()
    return out


def module_map_params(wiki: Wiki) -> dict[str, frozenset[str]] | None:
    """The map parameters Module:Check for unknown parameters accepts for
    mapframe_args and pushpin_map_args, read from the pages it loads them
    from, or from the module itself, or None if the bot can't tell.  A
    setting whose page it can't read is left out.  Templates using a setting
    that isn't here have their rules switched off."""
    page = wiki.page(UNKNOWN_CHECK_MODULE)
    try:
        source = page.text if page.exists() else ''
    except Exception as error:
        log.warning('Could not read %s: %s', UNKNOWN_CHECK_MODULE, error)
        return None
    titles = map_list_pages(source)
    if titles is not None:
        return _map_lists(wiki, titles)
    found = map_params(source)
    if found is None:
        log.warning("Could not find the map parameters' lists in %s", UNKNOWN_CHECK_MODULE)
    return found


def _map_lists(wiki: Wiki, titles: dict[str, str]) -> dict[str, frozenset[str]]:
    """{setting: the names on its page}, without any the bot can't read."""
    found: dict[str, frozenset[str]] = {}
    for setting, title in titles.items():
        try:
            page = wiki.page(title)
            names = listed_names(page.text) if page.exists() else None
        except Exception as error:
            log.warning('Could not read %s: %s', title, error)
            continue
        if names is None:
            log.warning('Could not find a list of parameters in %s', title)
            continue
        found[setting] = names
    return found


def template_params(wiki: Wiki, pages: list[WikiPage],
                    map_names: dict[str, frozenset[str]] | None = None
                    ) -> list[tuple[KnownParams | None, list[str]]]:
    """For each template, the parameters it accepts, or None if the bot
    can't tell, and the templates it passes them on to, if it's a wrapper.
    map_names are the module's map parameters (see module_map_params).

    The templates that wrappers pass their parameters on to are loaded
    together, a level of wrapping at a time, each one once: dozens of
    wrappers pass theirs on to Infobox settlement."""
    current = list(pages)
    wrappers: list[list[Wrapper]] = [[] for _ in pages]
    known: list[KnownParams | None] = [None] * len(pages)
    pending = list(range(len(pages)))
    while pending:
        follow: dict[int, str] = {}   # {index: the template its wrapper passes on to}
        for i in pending:
            known[i] = known_params(current[i].text, map_names)
            if known[i] is not None:
                continue
            wrapper = wrapper_call(current[i].text)
            if wrapper is None or len(wrappers[i]) == MAX_WRAPPERS:
                continue
            wrappers[i].append(wrapper)
            follow[i] = wrapper.template
        wrapped = _load_templates(wiki, set(follow.values()))
        pending = []
        for i, name in follow.items():
            page = wrapped[name]
            if page is not None:
                current[i] = page
                pending.append(i)
    results: list[tuple[KnownParams | None, list[str]]] = []
    for found, its_wrappers in zip(known, wrappers, strict=True):
        if found is not None:
            for wrapper in reversed(its_wrappers):
                found = WrappedParams(wrapper, found)
        results.append((found, [wrapper.template for wrapper in its_wrappers]))
    return results


def _load_templates(wiki: Wiki, names: set[str]) -> dict[str, WikiPage | None]:
    """{name: the template, after any redirect, or None if it doesn't exist}."""
    if not names:
        return {}
    pages = {name: wiki.page(name, ns=TEMPLATE_NAMESPACE) for name in sorted(names)}
    loaded = {page.title(): page for page in wiki.load(pages.values())}
    templates: dict[str, WikiPage | None] = {}
    for name, page in pages.items():
        page = loaded.get(page.title(), page)
        if page.exists() and page.isRedirectPage():
            page = page.getRedirectTarget()
        templates[name] = page if page.exists() else None
    return templates


def _one_per_template(ready: list[TemplateRules], redirected: dict[str, str],
                      report: Report) -> list[TemplateRules]:
    """Rule sets for the same template under different names, such as
    Infobox town and Infobox settlement, which it redirects to.  Only one set
    of rules can apply to a call of the template, so don't guess: keep the one
    named after the template itself, if there is one, and drop the others."""
    by_template: dict[str, list[TemplateRules]] = {}
    for target in ready:
        actual = redirected.get(target.template, target.template)
        by_template.setdefault(actual, []).append(target)
    dropped: set[int] = set()
    for actual, targets in by_template.items():
        if len(targets) == 1:
            continue
        own = next((t for t in targets if t.template == actual), None)
        if own is None:
            names = [target.template for target in targets]
            report.problems.append(msg.same_template_twice(names, actual))
            dropped |= {id(target) for target in targets}
            continue
        for target in targets:
            if target is not own:
                report.problems.append(
                    msg.rules_for_a_redirect(target.template, actual, own.rules.page))
                dropped.add(id(target))
    return [target for target in ready if id(target) not in dropped]


def template_categories(wiki: Wiki, knowns: list[KnownParams]) -> list[list[str] | None]:
    """For each template, the categories it puts an article in when it has
    an unknown parameter, or None if that can't be worked out."""
    texts = [known.unknown_text or '' for known in knowns]
    # Let MediaWiki expand {{main other}}, {{if empty}}, {{{template_name|}}}
    # and so on, as if for an article: all of them in as few requests as it can.
    to_expand = [i for i, text in enumerate(texts) if '{{' in text]
    expanded: dict[int, str | None] = dict.fromkeys(to_expand)
    if to_expand:
        try:
            expanded.update(zip(to_expand, wiki.expand_all([texts[i] for i in to_expand]),
                                strict=True))
        except Exception as error:
            log.warning("Couldn't expand the templates' unknown-parameter categories: %s", error)
    categories: list[list[str] | None] = []
    for i, text in enumerate(texts):
        result = expanded.get(i, text)
        categories.append(None if result is None else categories_in(result))
    return categories


def category_problem(ruleset: RuleSet, found: list[str] | None) -> str | None:
    """A report problem if the rule set watches a category the template
    doesn't use, else None."""
    if found is None or ruleset.category in found:
        return None
    if not found:
        return msg.no_category(ruleset.template)
    if ruleset.category_explicit:
        return msg.caption_category_wrong(ruleset.template, ruleset.category, found[0])
    return msg.unusual_category(ruleset.template, ruleset.category, found[0], ruleset.has_table)
