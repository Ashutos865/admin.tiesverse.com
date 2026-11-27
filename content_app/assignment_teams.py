"""HR department membership for Content Calendar assignment tracks."""
import re


TRACK_TEAM = {
    'content_assignees': 'content',
    'editor_assignees': 'content',
    'graphics_assignees': 'graphics',
}

HR_TEAM_DEPARTMENTS = {
    'content': 'CONTENT',
    'graphics': 'GRAPHIC',
}


def normalize_department(name):
    return re.sub(r'[^a-z]', '', str(name or '').lower())


def assignment_teams(departments):
    assigned = set(departments or [])
    return [team for team, department in HR_TEAM_DEPARTMENTS.items()
            if department in assigned]
