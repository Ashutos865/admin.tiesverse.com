const TRACK_TEAM = {
  content_assignees: 'content',
  editor_assignees: 'content',
  graphics_assignees: 'graphics',
};

export function eligibleAssignees(members, track) {
  const team = TRACK_TEAM[track];
  if (!team) return [];
  return members.filter((member) => member.assignment_teams?.includes(team));
}
