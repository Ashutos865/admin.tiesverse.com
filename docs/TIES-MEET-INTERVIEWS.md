# Ties Meet interviews with Google Calendar

Career and form response scheduling create an interview room in Ties Meet and
put its stable `/interview/{code}` URL in the Google Calendar event location and
description. Google Calendar still sends attendee invitations and RSVP updates.
No Google Meet conference is created for new interviews.

The first listed interviewer email owns the Ties Meet room. Other listed
interviewer emails receive host access when they use **Join as interviewer** in
the admin site. The booking account has no host access unless its email is in
that interviewer list. Candidates use the Calendar URL and wait for host
approval. Never put a short-lived host ticket in a Calendar invitation.

Configure `TIES_MEET_INTEGRATION_KEY` only on the Django server. Provision a
dedicated `admin-interviews` integration in Ties Meet with the admin site as its
origin, apply migration `049_external_interview_guest_links.sql`, and deploy
Ties Meet before switching the admin scheduler. The public guest link is an
explicit opt-in for interview sessions only. Soundboard and Spotify sharing
are unavailable in interview rooms.
