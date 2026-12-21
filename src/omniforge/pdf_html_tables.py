"""Compare engine HTML cells to structured output without rewriting emitted tables."""
import re
from .tables import _tables, validate_table_html
MAX_COMPARISONS = 256


def comparison_html(table, html):
    # OpenDataLoader emits no data-source-table attribute. The existing cell
    # validator requires an id: supply it to a comparison copy only.
    opening = re.match(r'<table\b[^>]*>', html, flags=re.I)
    if opening and not re.search(r'\bdata-source-table\s*=', opening.group(), flags=re.I):
        identity = table.get('id')
        if isinstance(identity, int) and not isinstance(identity, bool) and identity >= 0:
            return html[:opening.end()-1] + ' data-source-table="' + str(identity) + '"' + html[opening.end()-1:]
    return html


def report(markdown, document):
    findings = {'tables_seen': 0, 'tables_replaced': 0, 'tables_preserved': 0, 'tables_matched': 0,
                'issues': [], 'tables': [], 'status': 'comparison_incomplete',
                'basis': 'Engine HTML row/column spans and text compared to ODL JSON; output is unchanged; PDF coordinates checked separately'}
    html_tables = []
    for match in re.finditer(r'<table\b[\s\S]*?</table>', markdown, flags=re.I):
        findings['tables_preserved'] += 1
        if len(html_tables) < MAX_COMPARISONS:
            html_tables.append(match.group())
    try:
        for index, table in enumerate(_tables(document)):
            findings['tables_seen'] += 1
            if index >= MAX_COMPARISONS:
                continue
            if index >= len(html_tables):
                findings['issues'].append({'id': table.get('id'), 'issue': 'missing_html_table'})
                continue
            validation = validate_table_html(table, comparison_html(table, html_tables[index]))
            findings['tables'].append({'id': table.get('id'), 'page': table.get('page number'),
                                      'status': 'engine_html_grid_checked' if validation['valid'] else 'comparison_held',
                                      'span_preserved': validation['valid'], 'validation': validation})
            if validation['valid']:
                findings['tables_matched'] += 1
            else:
                findings['issues'].append({'id': table.get('id'), 'issue': validation['issue']})
    except RecursionError:
        findings['issues'].append({'id': None, 'issue': 'document_nesting_limit'})
    if findings['tables_seen'] != findings['tables_preserved']:
        findings['issues'].append({'id': None, 'issue': 'html_table_count_difference'})
    if max(findings['tables_seen'], findings['tables_preserved']) > MAX_COMPARISONS:
        findings['issues'].append({'id': None, 'issue': 'html_table_comparison_budget'})
    if not findings['issues'] and findings['tables_matched'] == findings['tables_seen']:
        findings['status'] = 'html_grid_checks_passed'
    return findings
