"""One-way Content Calendar export. The app is the only source of truth."""
import hashlib
import json

from accounts_app.models import Setting
from config import google_sheets

from .models import ContentItem

SETTING_ID = 'content_calendar_sheet_id'
SETTING_GID = 'content_calendar_sheet_gid'
SETTING_HASH = 'content_calendar_sheet_export_hash'
TAB = 'Content Calendar'
HEADER = [
    'Item ID', 'Title', 'Category', 'Type', 'Stage', 'Due Date', 'Release Date',
    'Platforms', 'Priority', 'Effort', 'Brief', 'Document URL', 'Posting URL',
    'Writer', 'Editor', 'Graphics',
]


def _rgb(hex_color):
    return {name: int(hex_color[index:index + 2], 16) / 255
            for name, index in [('red', 1), ('green', 3), ('blue', 5)]}


def _format_tab(sheet_id, gid):
    dark = _rgb('#20242A')
    white = _rgb('#FFFFFF')
    ink = _rgb('#24303A')
    orange = _rgb('#FF7900')
    requests = [
        {'updateSheetProperties': {
            'properties': {'sheetId': gid, 'gridProperties': {'frozenRowCount': 1},
                           'tabColorStyle': {'rgbColor': orange}},
            'fields': 'gridProperties.frozenRowCount,tabColorStyle'}},
        {'addBanding': {'bandedRange': {
            'range': {'sheetId': gid, 'startRowIndex': 0,
                      'startColumnIndex': 0, 'endColumnIndex': len(HEADER)},
            'rowProperties': {
                'headerColor': dark, 'firstBandColor': white,
                'secondBandColor': _rgb('#F4F6F8'),
            }}}},
        {'repeatCell': {'range': {'sheetId': gid, 'startRowIndex': 0,
                                  'endRowIndex': 1, 'startColumnIndex': 0,
                                  'endColumnIndex': len(HEADER)},
                        'cell': {'userEnteredFormat': {
                            'backgroundColor': dark, 'textFormat': {
                                'foregroundColor': white, 'bold': True, 'fontSize': 10},
                            'verticalAlignment': 'MIDDLE',
                        }}, 'fields': 'userEnteredFormat'}},
        {'repeatCell': {'range': {'sheetId': gid, 'startRowIndex': 1,
                                  'startColumnIndex': 0, 'endColumnIndex': len(HEADER)},
                        'cell': {'userEnteredFormat': {
                            'textFormat': {'foregroundColor': ink, 'fontSize': 10},
                            'verticalAlignment': 'MIDDLE',
                        }}, 'fields': 'userEnteredFormat.textFormat,userEnteredFormat.verticalAlignment'}},
        {'updateDimensionProperties': {
            'range': {'sheetId': gid, 'dimension': 'ROWS', 'startIndex': 0, 'endIndex': 1},
            'properties': {'pixelSize': 40}, 'fields': 'pixelSize'}},
        {'updateDimensionProperties': {
            'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': 0,
                      'endIndex': len(HEADER)},
            'properties': {'pixelSize': 145}, 'fields': 'pixelSize'}},
        {'updateDimensionProperties': {
            'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': 0,
                      'endIndex': 1},
            'properties': {'pixelSize': 70}, 'fields': 'pixelSize'}},
        {'updateDimensionProperties': {
            'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': 1,
                      'endIndex': 2},
            'properties': {'pixelSize': 320}, 'fields': 'pixelSize'}},
        {'updateDimensionProperties': {
            'range': {'sheetId': gid, 'dimension': 'COLUMNS', 'startIndex': 10,
                      'endIndex': 11},
            'properties': {'pixelSize': 350}, 'fields': 'pixelSize'}},
        {'setBasicFilter': {'filter': {'range': {'sheetId': gid,
            'startRowIndex': 0, 'startColumnIndex': 0,
            'endColumnIndex': len(HEADER)}}}},
    ]
    for column, states in [
        (4, [('writing', '#E8F1FF', '#174EA6'), ('editing', '#FEF0E2', '#A64900'),
             ('designing', '#F0E9FC', '#6B3BB5'), ('published', '#E3F4E9', '#197146'),
             ('rejected', '#FBE8E7', '#B42318'), ('reassigned', '#FFF1D6', '#8E5A00')]),
        (8, [('urgent', '#FBE8E7', '#B42318'), ('high', '#FEF0E2', '#A64900'),
             ('medium', '#E8F1FF', '#174EA6'), ('low', '#E3F4E9', '#197146')]),
    ]:
        for label, fill, text in states:
            requests.append({'addConditionalFormatRule': {
                'rule': {'ranges': [{'sheetId': gid, 'startRowIndex': 1,
                                     'startColumnIndex': column,
                                     'endColumnIndex': column + 1}],
                         'booleanRule': {'condition': {'type': 'TEXT_EQ',
                                                       'values': [{'userEnteredValue': label}]},
                                         'format': {'backgroundColor': _rgb(fill),
                                                    'textFormat': {'foregroundColor': _rgb(text),
                                                                   'bold': True}}}},
                'index': 0,
            }})
    google_sheets.batch_update(sheet_id, requests)


def get_link():
    sid = Setting.objects.filter(key=SETTING_ID).values_list('value', flat=True).first()
    if not sid:
        return None
    gid = Setting.objects.filter(key=SETTING_GID).values_list('value', flat=True).first()
    return {'id': sid, 'url': f'https://docs.google.com/spreadsheets/d/{sid}/edit'
            + (f'#gid={gid}' if gid else '')}


def _rows():
    items = (ContentItem.objects.filter(archived_at__isnull=True)
             .select_related('category')
             .prefetch_related('content_assignees', 'editor_assignees', 'graphics_assignees')
             .order_by('id'))
    rows = [HEADER]
    for item in items:
        people = [', '.join(m.candidate_name for m in members.all()) for members in (
            item.content_assignees, item.editor_assignees, item.graphics_assignees)]
        rows.append([
            str(item.id), item.title,
            item.category.name if item.category_id and item.category else '',
            item.content_type, item.status, str(item.due_date or ''),
            str(item.release_date or ''), ', '.join(item.platforms or []),
            item.priority, item.effort, item.notes, item.doc_url, item.posting_url,
            *people,
        ])
    return rows


def _fingerprint(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=True).encode()).hexdigest()


def export_if_changed(force=False):
    link = get_link()
    if not link:
        return {'connected': False, 'updated': False, 'rows': 0}
    rows = _rows()
    fingerprint = _fingerprint(rows)
    previous = Setting.objects.filter(key=SETTING_HASH).values_list('value', flat=True).first()
    if not force and previous == fingerprint:
        return {'connected': True, 'updated': False, 'rows': len(rows) - 1}
    google_sheets.write_tab(link['id'], TAB, rows)
    Setting.objects.update_or_create(key=SETTING_HASH, defaults={'value': fingerprint})
    return {'connected': True, 'updated': True, 'rows': len(rows) - 1}


def connect(share_with='', existing_url=''):
    if not google_sheets.is_configured():
        raise google_sheets.SheetsError('Google Sheets is not configured on the server.')
    if get_link():
        raise google_sheets.SheetsError('A calendar sheet is already connected. Disconnect it first.')
    sid = google_sheets.sheet_id_from_url(existing_url) if existing_url else ''
    if existing_url and not sid:
        raise ValueError('Enter a valid Google Sheets link.')
    if sid:
        gid = google_sheets.ensure_tab(sid, TAB)
        existing = google_sheets.read_tab(sid, TAB)
        if existing and any(any(str(cell).strip() for cell in row) for row in existing):
            raise ValueError('The Content Calendar tab already has data. Connect a blank spreadsheet instead.')
    else:
        created = google_sheets.create_spreadsheet('Tiesverse Content Calendar', tab_title=TAB)
        sid = created['id']
        gid = google_sheets.ensure_tab(sid, TAB)
    rows = _rows()
    google_sheets.write_tab(sid, TAB, rows)
    _format_tab(sid, gid)
    Setting.objects.update_or_create(key=SETTING_ID, defaults={'value': sid})
    Setting.objects.update_or_create(key=SETTING_GID, defaults={'value': str(gid)})
    Setting.objects.update_or_create(key=SETTING_HASH, defaults={'value': _fingerprint(rows)})
    shared = None
    if share_with:
        shared = google_sheets.share_with(sid, share_with.strip(), role='reader')
    return {'url': f'https://docs.google.com/spreadsheets/d/{sid}/edit#gid={gid}',
            'rows': len(rows) - 1, 'shared': shared}


def disconnect():
    Setting.objects.filter(key__in=[SETTING_ID, SETTING_GID, SETTING_HASH]).delete()
