"""Shared rules: one page of rules for every template that uses a setting."""

from pathlib import Path

import pytest
from fakes import (
    OFFICEHOLDER_REVISION,
    OFFICEHOLDER_RULES,
    UNKNOWN_CHECK_SOURCE,
    FakePage,
    link_rule,
    options,
    rules_page,
    wiki_for,
)

from parambot.bot import ParamBot
from parambot.fixer import TemplateRules, fix_wikitext
from parambot.messages import plain
from parambot.rules import parse_config, parse_shared
from parambot.rulespages import read_rules_files
from parambot.templatescan import known_params, map_params

MAPFRAME = 'Shared/Mapframe'
MAPFRAME_REVISION = 3001
MAPFRAME_RULES = ('{| class="wikitable"\n|+ Templates using {{para|mapframe_args}}\n'
                  '! Old !! New\n|-\n| {{para|mapframe-zoom}} || {{para|mapframe_zoom}}\n|}\n')
MODULE = 'Module:Check for unknown parameters'
# The module once it no longer accepts the old names.
CONVERTED = UNKNOWN_CHECK_SOURCE.replace('mapframe-zoom', 'mapframe_zoom')
EXAMPLE = Path(__file__).parent.parent / 'examples' / 'rules' / 'Shared' / 'Mapframe.mediawiki'


def category(template):
    return f'Category:Pages using {template[0].lower()}{template[1:]} with unknown parameters'


def template(name, extra='|mapframe_args=y', watched=None):
    return FakePage(f'Template:{name}', '{{#invoke:Check for unknown parameters|check'
                    f'|unknown=[[{watched or category(name)}|_VALUE_]]{extra}|name|zoom}}}}')


def own_rules(name, *pairs):
    rows = ''.join(f'|-\n| {{{{para|{old}}}}} || {{{{para|{new}}}}}\n' for old, new in pairs)
    return f'{{|\n|+ {{{{tl|{name}}}}}\n{rows}|}}\n'


class Setup:
    """A wiki with Infobox building's rules and the shared mapframe rules."""

    def __init__(self, tmp_path, *, module=CONVERTED, shared=MAPFRAME_RULES, flagged=(),
                 building=(('nome', 'name'),), index=None, **opts):
        self.opts = options(out_dir=str(tmp_path), live=True, **opts)
        listing = index or ('== Active ==\n' + link_rule('Infobox building', 2001)
                            + link_rule(MAPFRAME, MAPFRAME_REVISION))
        self.wiki = wiki_for(self.opts, **{
            self.opts.rules_page: FakePage(self.opts.rules_page, listing,
                                           protection={'edit': ('templateeditor', 'infinity')}),
            MODULE: FakePage(MODULE, module)})
        self.wiki.add(
            rules_page(self.opts, 'Infobox building',
                       own_rules('Infobox building', *building), 2001),
            rules_page(self.opts, MAPFRAME, shared, MAPFRAME_REVISION),
            template('Infobox building'))
        self.wiki.flagged = ['Template:Infobox building', *(f'Template:{f}' for f in flagged)]

    def article(self, infobox, text='|mapframe-zoom=9', watched=None):
        page = FakePage(f'Article on {infobox}', f'{{{{{infobox}|name=A{text}}}}}')
        self.wiki.populate(watched or category(infobox), page)
        return page

    def run(self):
        return ParamBot(self.wiki, self.opts).run()

    def said(self, lines):
        return [plain(line) for line in lines if MAPFRAME in line]


# -- reading them ----------------------------------------------------------

def test_a_shared_page_names_the_setting_its_for():
    config = parse_shared(MAPFRAME_RULES, MAPFRAME)
    [shared] = config.shared
    assert (shared.setting, shared.template) == ('mapframe_args', MAPFRAME)
    assert shared.renames['mapframe-zoom'].new == 'mapframe_zoom'
    assert (config.rulesets, config.problems) == ({}, [])


@pytest.mark.parametrize('caption, said', [
    ('Mapframe', 'it names none'),
    ('Templates using {{para|mapframe_arg}}', 'it names "mapframe_arg"'),
    ('{{para|mapframe_args}} {{para|pushpin_map_args}}',
     'it names "mapframe_args" and "pushpin_map_args"')])
def test_a_shared_page_must_name_one_setting(caption, said):
    config = parse_shared(MAPFRAME_RULES.replace('Templates using {{para|mapframe_args}}', caption),
                          MAPFRAME)
    assert config.shared == []
    [problem] = config.problems
    assert said in plain(problem)
    assert 'with "mapframe_args" or "pushpin_map_args".' in plain(problem)


def test_files_in_a_shared_directory_are_shared_rules(tmp_path):
    (tmp_path / 'Shared').mkdir()
    (tmp_path / 'Shared' / 'Mapframe.mediawiki').write_text(MAPFRAME_RULES)
    (tmp_path / 'Infobox_officeholder.mediawiki').write_text(OFFICEHOLDER_RULES)
    config = read_rules_files([str(tmp_path)])
    assert list(config.rulesets) == ['Infobox officeholder']
    assert [shared.template for shared in config.shared] == [MAPFRAME]
    assert config.problems == []


# -- using them ------------------------------------------------------------

def test_one_page_fixes_every_template_with_the_setting(tmp_path):
    setup = Setup(tmp_path, flagged=['Infobox road'])
    building, road = setup.article('Infobox building'), setup.article('Infobox road')
    setup.wiki.add(template('Infobox road'))
    report = setup.run()
    assert building.text == '{{Infobox building|name=A|mapframe_zoom=9}}'
    assert road.text == '{{Infobox road|name=A|mapframe_zoom=9}}'
    # The summaries link to the page the rule is on.
    for page in (building, road):
        assert f'[[Special:Permalink/{MAPFRAME_REVISION}|rules]]' in page.summaries[0]
    assert setup.said(report.notes) == [
        'Shared/Mapframe is also used for 1 template with no rules page: Infobox road. To keep '
        'one out, list a rules page for it under "== Inactive ==".']
    assert report.problems == []
    assert (report.rules_pages_active, report.rules) == (2, 2)


def test_templates_without_the_setting_are_left_alone(tmp_path):
    setup = Setup(tmp_path, flagged=['Infobox book'])
    # Found by the search, but only because of a comment.
    setup.wiki.add(template('Infobox book', extra='<!-- mapframe_args=y -->'))
    book = setup.article('Infobox book')
    setup.run()
    assert book.saved == []


def test_a_wrapper_gets_the_wrapped_templates_shared_rules(tmp_path):
    setup = Setup(tmp_path, index='== Active ==\n' + link_rule('Infobox tower', 2002)
                  + link_rule(MAPFRAME, MAPFRAME_REVISION))
    setup.wiki.add(
        rules_page(setup.opts, 'Infobox tower', own_rules('Infobox tower', ('nome', 'name')), 2002),
        FakePage('Template:Infobox tower',
                 '{{#invoke:Template wrapper|wrap|_template=Infobox building}}'))
    tower = setup.article('Infobox tower')
    # It has the category of the template it wraps, which its caption doesn't say.
    setup.wiki.populate(category('Infobox tower'), tower)
    setup.run()
    assert tower.text == '{{Infobox tower|name=A|mapframe_zoom=9}}'


def test_a_templates_own_rule_wins(tmp_path):
    setup = Setup(tmp_path, building=(('mapframe-zoom', 'zoom'),))
    page = setup.article('Infobox building')
    setup.run()
    assert page.text == '{{Infobox building|name=A|zoom=9}}'
    assert '[[Special:Permalink/2001|rules]]' in page.summaries[0]


def test_own_rows_that_disagree_keep_a_shared_rule_out(tmp_path):
    setup = Setup(tmp_path, building=(('mapframe-zoom', 'zoom'), ('mapframe-zoom', 'name'),
                                      ('nome', 'name')))
    page = setup.article('Infobox building')
    setup.run()
    assert page.saved == []


@pytest.mark.parametrize('building', [
    (('mapframe-zoom#', 'zoom#'), ('mapframe-zoom#', 'name#')),
    (('mapframe-zoom', 'zom'), ('zom', 'mapframe-zoom'))], ids=['numbered', 'loop'])
def test_own_rows_that_cant_be_used_keep_a_shared_rule_out(tmp_path, building):
    # Rows with "#" that disagree, and renames that go round in a circle.
    setup = Setup(tmp_path, building=(*building, ('nome', 'name')))
    page = setup.article('Infobox building')
    setup.run()
    assert page.saved == []


def test_own_rows_that_disagree_only_keep_out_the_names_they_cover(tmp_path):
    setup = Setup(tmp_path, building=(('zoom#', 'name#'), ('zoom#', 'nome#')))
    page = setup.article('Infobox building')
    setup.run()
    assert page.text == '{{Infobox building|name=A|mapframe_zoom=9}}'


def test_a_summary_for_both_kinds_of_rule_links_to_the_index(tmp_path):
    setup = Setup(tmp_path)
    page = FakePage('Both', '{{Infobox building|nome=A|mapframe-zoom=9}}')
    setup.wiki.populate(category('Infobox building'), page)
    setup.run()
    assert page.text == '{{Infobox building|name=A|mapframe_zoom=9}}'
    assert f'[[{setup.opts.rules_page}|rules]]' in page.summaries[0]


def test_shared_rules_that_disagree_are_left_for_a_human():
    building = parse_config(own_rules('Infobox building', ('nome', 'name')))
    pushpin = MAPFRAME_RULES.replace('mapframe_args', 'pushpin_map_args')
    other = parse_shared(pushpin.replace('mapframe_zoom', 'pushpin_map'), 'Shared/Pushpin')
    shared = (*parse_shared(MAPFRAME_RULES, MAPFRAME).shared, *other.shared)
    target = TemplateRules(building.rulesets['Infobox building'],
                           frozenset({'Infobox building'}), shared=shared)
    result = fix_wikitext('{{Infobox building|mapframe-zoom=9}}', [target])
    assert not result.changed
    assert plain(result.issues[0].reason).startswith('more than one rule matches it')


# -- while the module still accepts the old names --------------------------

def test_they_wait_until_the_module_drops_the_old_names(tmp_path):
    setup = Setup(tmp_path, module=UNKNOWN_CHECK_SOURCE, flagged=['Infobox road'])
    setup.wiki.add(template('Infobox road'))
    page = setup.article('Infobox building')
    report = setup.run()
    assert page.saved == []
    assert setup.said(report.notes)[-1] == (
        'Shared/Mapframe: 1 rule waits on all 2 templates they are for, which still accept the '
        'old names. That is normal: they start working on each template once it drops those '
        'names.')
    assert report.problems == []   # not that the templates refuse the new names


def test_a_misspelt_new_name_is_reported_once(tmp_path):
    names = [f'Infobox {n}' for n in 'abcdefg']
    setup = Setup(tmp_path, shared=MAPFRAME_RULES.replace('mapframe_zoom', 'mapframe_zom'),
                  flagged=names)
    setup.wiki.add(*map(template, names))
    report = setup.run()
    assert [plain(problem) for problem in report.problems] == [
        'Shared/Mapframe: the rule "mapframe-zoom" → "mapframe_zom" renames to a parameter that '
        'Infobox building, Infobox a, Infobox b, Infobox c, Infobox d and 3 more do not accept. '
        'Check the spelling of "mapframe_zom".']


# -- approval, pausing and templates with no rules page --------------------

def test_an_edit_to_a_shared_page_does_nothing_until_approved(tmp_path):
    setup = Setup(tmp_path)
    shared = setup.wiki.pages[f'{setup.opts.rules_page}/{MAPFRAME}']
    shared.history = {MAPFRAME_REVISION: MAPFRAME_RULES}
    shared.text, shared.latest_revision_id = MAPFRAME_RULES.replace('_zoom', '_vandal'), 3002
    page = setup.article('Infobox building')
    report = setup.run()
    assert page.text == '{{Infobox building|name=A|mapframe_zoom=9}}'
    assert any('have changed since their approved revision' in note
               for note in setup.said(report.notes))


@pytest.mark.parametrize('listing, noted', [
    ('== Inactive ==\n' + link_rule(MAPFRAME, MAPFRAME_REVISION), 'Inactive, so checked'),
    ('', "aren't listed on")])
def test_paused_or_unlisted_shared_rules_are_not_used(tmp_path, listing, noted):
    setup = Setup(tmp_path, flagged=['Infobox road'], index='== Active ==\n'
                  + link_rule('Infobox building', 2001) + listing)
    setup.wiki.add(template('Infobox road'))
    pages = [setup.article('Infobox building'), setup.article('Infobox road')]
    report = setup.run()
    assert [page.saved for page in pages] == [[], []]
    assert any(noted in note for note in setup.said(report.notes))


@pytest.mark.parametrize('revision', [2001, ''])
def test_a_template_listed_as_inactive_is_kept_out(tmp_path, revision):
    # Even if its page has no approved revision, so its rules can't be read.
    setup = Setup(tmp_path, index='== Active ==\n' + link_rule(MAPFRAME, MAPFRAME_REVISION)
                  + '== Inactive ==\n' + link_rule('Infobox building', revision))
    page = setup.article('Infobox building')
    setup.run()
    assert page.saved == []


def test_two_pages_for_one_setting_are_both_ignored(tmp_path):
    index = ('== Active ==\n' + link_rule('Infobox building', 2001)
             + link_rule(MAPFRAME, MAPFRAME_REVISION) + link_rule('Shared/Maps', 3002))
    setup = Setup(tmp_path, index=index)
    setup.wiki.add(rules_page(setup.opts, 'Shared/Maps', MAPFRAME_RULES, 3002))
    page = setup.article('Infobox building')
    report = setup.run()
    assert page.saved == []
    assert setup.said(report.problems) == [
        'Shared/Mapframe and Shared/Maps are both shared rules for templates using '
        '"mapframe_args", so the bot ignored them. Put all of the rules for a setting on one '
        'page.']


def test_a_template_with_an_unusual_category_needs_no_caption(tmp_path):
    watched = 'Category:Road articles to check'
    setup = Setup(tmp_path, flagged=['Infobox road'])
    setup.wiki.add(template('Infobox road', watched=watched))
    road = setup.article('Infobox road', watched=watched)
    report = setup.run()
    assert road.text == '{{Infobox road|name=A|mapframe_zoom=9}}'
    assert report.problems == []


def test_a_template_whose_rules_are_under_a_redirect_is_not_added_again(tmp_path):
    setup = Setup(tmp_path, index='== Active ==\n' + link_rule('Infobox edifice', 2002)
                  + link_rule(MAPFRAME, MAPFRAME_REVISION))
    actual = setup.wiki.pages['Template:Infobox building']
    setup.wiki.add(
        FakePage('Template:Infobox edifice', redirect_to=actual),
        rules_page(setup.opts, 'Infobox edifice',
                   own_rules('Infobox edifice', ('nome', 'name')), 2002))
    report = setup.run()
    assert not any('no rules page' in note for note in setup.said(report.notes))


@pytest.mark.parametrize('heading, revision, templates', [
    ('Inactive', '', ()),
    ('Active', '', ()),
    ('Inactive', 2002, ('Infobox building',)),
    ('Active', 2002, ('Infobox building',))])
def test_a_template_listed_under_a_redirect_is_kept_out(tmp_path, heading, revision, templates):
    # Even if its rules weren't read, with no approved revision, or aren't
    # used, with --template naming the template itself.
    setup = Setup(tmp_path, templates=templates, index='== Active ==\n'
                  + link_rule(MAPFRAME, MAPFRAME_REVISION)
                  + f'== {heading} ==\n' + link_rule('Infobox edifice', revision))
    actual = template('Infobox building')
    edifice = FakePage('Template:Infobox edifice', redirect_to=actual)
    actual._redirects.append(edifice)
    setup.wiki.add(actual, edifice, rules_page(
        setup.opts, 'Infobox edifice',
        own_rules('Infobox edifice', ('mapframe-zoom', 'zoom')), 2002))
    page = setup.article('Infobox building')
    report = setup.run()
    assert page.saved == []
    assert not any('no rules page' in note for note in setup.said(report.notes))


def test_a_failed_search_only_leaves_out_templates_without_rules_pages(tmp_path):
    setup = Setup(tmp_path, flagged=['Infobox road'])
    setup.wiki.add(template('Infobox road'))
    setup.wiki.flagged = ConnectionError('search is down')
    building, road = setup.article('Infobox building'), setup.article('Infobox road')
    report = setup.run()
    assert (len(building.saved), road.saved) == (1, [])
    assert any('failed, so this run used the shared rules only' in plain(n) for n in report.notes)


def test_the_template_option_limits_shared_rules_too(tmp_path):
    setup = Setup(tmp_path, flagged=['Infobox road'], templates=('Infobox road',))
    setup.wiki.add(template('Infobox road'))
    building, road = setup.article('Infobox building'), setup.article('Infobox road')
    setup.run()
    assert (building.saved, len(road.saved)) == ([], 1)


def test_no_search_without_shared_rules(tmp_path):
    setup = Setup(tmp_path, index='== Active ==\n'
                  + link_rule('Infobox officeholder', OFFICEHOLDER_REVISION))
    setup.run()
    assert setup.wiki.requests['templates_with_setting'] == 0


# -- the real page ---------------------------------------------------------

def test_the_mapframe_page_only_turns_hyphens_into_underscores():
    [shared] = parse_shared(EXAMPLE.read_text(encoding='utf-8'), MAPFRAME).shared
    assert shared.setting == 'mapframe_args' and len(shared) == 43
    assert all('-' in old and rule.new == old.replace('-', '_')
               for old, rule in shared.renames.items())


def test_the_setting_is_read_from_the_check():
    names = map_params(UNKNOWN_CHECK_SOURCE)
    known = known_params(template('T').text, names)
    assert known.settings == {'mapframe_args'}
    assert known_params(template('T', '|mapframe_args=').text, names).settings == set()

