import uuid

from django.db import models
from django.utils.text import slugify as _slugify


# ── Article (stored as 'departments' table in migration) ──────────────────────
class Department(models.Model):
    slug = models.SlugField(max_length=255, unique=True)
    title = models.CharField(max_length=255)
    dek = models.TextField(blank=True)
    cat = models.CharField(max_length=100, blank=True)
    topic = models.CharField(max_length=100, blank=True)
    kind = models.CharField(
        max_length=20,
        choices=[('Article', 'Article'), ('Report', 'Report'), ('Brief', 'Brief'), ('Analysis', 'Analysis')],
        default='Article',
    )
    date = models.CharField(max_length=50, blank=True)
    read_time = models.CharField(max_length=30, blank=True)
    cover_url = models.CharField(max_length=500)
    featured = models.BooleanField(default=False)
    published = models.BooleanField(default=True)

    # ── The actual article content + attribution (what readers read) ──
    body = models.TextField(blank=True, help_text='Article body (HTML)')
    author = models.CharField(max_length=200, blank=True)
    author_role = models.CharField(max_length=200, blank=True)
    tags = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'departments'
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def to_supabase_dict(self):
        return {
            'slug':        self.slug,
            'title':       self.title,
            'dek':         self.dek,
            'cat':         self.cat,
            'topic':       self.topic,
            'kind':        self.kind,
            'date':        self.date,
            'read_time':   self.read_time,
            'cover_url':   self.cover_url,
            'featured':    self.featured,
            'published':   self.published,
            'body':        self.body,
            'author':      self.author,
            'author_role': self.author_role,
            'tags':        self.tags,
        }


# Keep 'Article' as an alias so existing views/serializers don't break
Article = Department


# ── Event ─────────────────────────────────────────────────────────────────────
class Event(models.Model):
    title = models.CharField(max_length=255)
    created_by_email = models.EmailField(blank=True)
    public_faqs = models.JSONField(default=list, blank=True)
    interesting_facts = models.JSONField(default=list, blank=True)
    category = models.CharField(
        max_length=50, blank=True,
        choices=[('Summit', 'Summit'), ('Salon', 'Salon'), ('Meetup', 'Meetup'),
                 ('Workshop', 'Workshop'), ('Roundtable', 'Roundtable'), ('Other', 'Other')],
    )
    city = models.CharField(max_length=100, blank=True)
    venue = models.CharField(max_length=255, blank=True)
    date = models.CharField(max_length=50)
    time = models.CharField(max_length=50, blank=True)
    host = models.CharField(max_length=255, blank=True)
    price = models.IntegerField(default=0)
    orig_price = models.IntegerField(blank=True, null=True)
    capacity = models.IntegerField(blank=True, null=True)
    attended = models.CharField(max_length=100, blank=True)
    note = models.TextField(blank=True)
    flagship = models.BooleanField(default=False)
    past = models.BooleanField(default=False)
    cover_url = models.URLField(blank=True)
    register_url = models.URLField(blank=True)
    certificate_template_id   = models.CharField(max_length=255, blank=True)
    certificate_template_name = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'events'

    def __str__(self):
        return self.title

    def to_supabase_dict(self):
        return {
            'title':        self.title,
            'category':     self.category,
            'city':         self.city,
            'venue':        self.venue,
            'date':         self.date,
            'time':         self.time,
            'host':         self.host,
            'price':        self.price,
            'orig_price':   self.orig_price,
            'capacity':     self.capacity,
            'attended':     self.attended,
            'note':         self.note,
            'flagship':     self.flagship,
            'past':         self.past,
            'cover_url':    self.cover_url,
            'register_url': self.register_url,
        }


# ── EventSpeaker (guests / past speakers) ─────────────────────────────────────
class EventSpeaker(models.Model):
    name = models.CharField(max_length=255)
    role = models.CharField(max_length=255)
    org = models.CharField(max_length=255, blank=True)
    photo_url = models.URLField(blank=True)
    quote = models.TextField(blank=True)
    featured = models.BooleanField(default=False)
    # Which webinar/workshop this guest belongs to. Null = a legacy/global guest
    # added before guests were tied to events.
    event = models.ForeignKey(
        'EventRegistration', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='guests', db_constraint=False,
    )
    # Unpublished guests exist in the admin guest list but are NOT synced to the
    # website. They publish automatically when their webinar ends. Default True
    # so every pre-existing guest stays live untouched.
    published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'event_speakers'

    def __str__(self):
        return self.name

    def to_supabase_dict(self):
        return {
            'name':      self.name,
            'role':      self.role,
            'org':       self.org,
            'photo_url': self.photo_url,
            'quote':     self.quote,
            'featured':  self.featured,
        }


# Keep 'Guest' as alias
Guest = EventSpeaker


# ── TeamMember ────────────────────────────────────────────────────────────────
class TeamMember(models.Model):
    name = models.CharField(max_length=255)
    role = models.CharField(max_length=255)
    bio = models.TextField(blank=True)
    photo_url = models.URLField(blank=True)
    department = models.CharField(max_length=100, blank=True)
    is_founder = models.BooleanField(default=False)
    display_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'team_members'
        ordering = ['display_order']

    def __str__(self):
        return self.name

    def to_supabase_dict(self):
        return {
            'name':          self.name,
            'role':          self.role,
            'bio':           self.bio,
            'photo_url':     self.photo_url,
            'department':    self.department,
            'is_founder':    self.is_founder,
            'display_order': self.display_order,
        }


# ── EventRegistration (webinar / workshop listings) ───────────────────────────
class EventRegistration(models.Model):
    kind = models.CharField(
        max_length=20,
        choices=[('webinar', 'Webinar'), ('workshop', 'Workshop')],
        default='workshop',
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    created_by_email = models.EmailField(blank=True)
    public_faqs = models.JSONField(default=list, blank=True)
    interesting_facts = models.JSONField(default=list, blank=True)
    # What was typed, exactly as typed. Kept as the thing shown to visitors,
    # because "26th and 27th September 2026" reads better than any format a
    # machine would choose, and because nothing already written here is lost.
    date = models.CharField(max_length=50, blank=True)
    time_tz = models.CharField(max_length=50, blank=True)

    # ── the real dates, for sorting and for sessions on more than one day ──
    #
    # The free text above cannot be sorted on: '26th and 27th September 2026'
    # parses as nothing at all, so a workshop with two days sank out of
    # "upcoming" entirely and looked like it had never been scheduled.
    #
    # start_date is the day it begins. end_date is the day it ends, and is set
    # only when a session genuinely has a second day — a one-day session leaves
    # it blank rather than repeating the start.
    #
    # These are two separate days, not a continuous run. A workshop on the 26th
    # and the 27th meets on those two days; nothing here claims it runs
    # straight through the night between them.
    start_date = models.DateField(null=True, blank=True, db_index=True)
    end_date = models.DateField(null=True, blank=True)

    host = models.CharField(max_length=255, blank=True)
    host_image_url = models.URLField(max_length=500, blank=True)
    price = models.PositiveIntegerField(default=0)
    recovery_discount_inr = models.PositiveIntegerField(
        default=0, help_text='Optional INR discount offered once after an unpaid checkout is four hours old.')
    cover_url = models.URLField(blank=True)
    register_url = models.URLField(blank=True)
    status = models.CharField(
        max_length=10,
        choices=[('upcoming', 'Upcoming'), ('past', 'Past')],
        default='upcoming',
    )
    # Certificate distribution — assigned from Certificate Portal
    certificate_template_id   = models.CharField(max_length=255, blank=True)
    certificate_template_name = models.CharField(max_length=255, blank=True)
    # Automatic certificates: <delay> hours after the meeting ends, the
    # send_webinar_certificates job mails everyone in <audience> their
    # certificate (number, QR, verify record) — nobody opens the Emails tab.
    auto_certificates = models.BooleanField(default=False)
    certificate_wording = models.JSONField(default=dict, blank=True)
    certificate_review_fingerprint = models.CharField(max_length=64, blank=True)
    certificate_reviewed_at = models.DateTimeField(null=True, blank=True)
    certificate_reviewed_by = models.CharField(max_length=200, blank=True)
    auto_certificates_audience = models.CharField(
        max_length=12, default='attended',
        choices=[('attended', 'Marked attended'), ('confirmed', 'Everyone confirmed')])
    auto_certificates_delay_hours = models.PositiveSmallIntegerField(default=4)
    auto_certificates_sent_at = models.DateTimeField(null=True, blank=True)
    auto_certificates_note = models.CharField(max_length=300, blank=True)
    # Optional extra PDF(s) that ride on the automatic certificate mail —
    # [{url, filename, bytes}], the same file(s) to everyone. Kept on record.
    auto_certificates_attachments = models.JSONField(default=list, blank=True)
    # Pause the day-before / last-hour reminders for this webinar only.
    reminders_paused = models.BooleanField(default=False)

    # Meeting (Google Meet via Calendar) — one link per event; only paid registrants receive it
    meeting_link = models.CharField(max_length=500, blank=True)
    calendar_event_id = models.CharField(max_length=255, blank=True)
    meeting_start = models.DateTimeField(null=True, blank=True)
    meeting_duration_min = models.PositiveIntegerField(default=60)
    # Meeting host controls (applied via the Meet API in Phase C)
    meeting_join_access = models.CharField(
        max_length=12, default='invited',
        choices=[('open', 'Anyone with link'), ('org', 'Same org'), ('invited', 'Invited only')],
    )
    meeting_guests_see_each_other = models.BooleanField(default=False)
    meeting_moderation = models.BooleanField(default=True)         # host-only present/chat
    meeting_auto_record = models.BooleanField(default=False)
    meeting_hosts = models.JSONField(default=list, blank=True)     # host emails (get invite + moderation)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'event_registrations'

    def save(self, *args, **kwargs):
        if self.title:
            # Plural: the website routes are /webinars/<slug> and
            # /workshops/<slug>. The singular forms 404, so every registration
            # link generated before this was a dead link.
            kind_path = 'webinars' if self.kind == 'webinar' else 'workshops'
            self.register_url = f'https://tiesverse.com/{kind_path}/{_slugify(self.title)}'
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title

    def to_supabase_dict(self):
        return {
            'kind':         self.kind,
            'title':        self.title,
            'description':  self.description,
            'date':         self.date,
            'time_tz':      self.time_tz,
            'host':         self.host,
            'host_image_url': self.host_image_url,
            'price':        self.price,
            'cover_url':    self.cover_url,
            'register_url': self.register_url,
            'status':       self.status,
        }


# Keep 'Workshop' as alias
Workshop = EventRegistration


# ── TeamMemberSocial (YouTube videos) ─────────────────────────────────────────
class TeamMemberSocial(models.Model):
    title = models.CharField(max_length=255)
    video_id = models.CharField(max_length=20)
    thumbnail_url = models.URLField(blank=True)
    published_at = models.CharField(max_length=50, blank=True)
    category = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'team_member_socials'

    def __str__(self):
        return self.title

    def to_supabase_dict(self):
        return {
            'title':         self.title,
            'video_id':      self.video_id,
            'thumbnail_url': self.thumbnail_url,
            'published_at':  self.published_at,
            'category':      self.category,
        }


# Keep 'YouTubeVideo' as alias
YouTubeVideo = TeamMemberSocial


# ── WebinarListing (webinars on tiesverse.com landing) ────────────────────────
class WebinarListing(models.Model):
    title = models.CharField(max_length=255)
    speaker = models.CharField(max_length=255, blank=True)
    org = models.CharField(max_length=255, blank=True)
    date = models.CharField(max_length=50, blank=True)
    time_tz = models.CharField(max_length=50, blank=True)
    cover_url = models.URLField(blank=True)
    registration_link = models.URLField(blank=True)
    status = models.CharField(max_length=10, default='upcoming')
    kind = models.CharField(max_length=50, default='webinar')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'webinars'

    def __str__(self):
        return self.title

    def to_supabase_dict(self):
        return {
            'title':             self.title,
            'speaker':           self.speaker,
            'org':               self.org,
            'date':              self.date,
            'time_tz':           self.time_tz,
            'cover_url':         self.cover_url,
            'registration_link': self.registration_link,
            'status':            self.status,
            'kind':              self.kind,
        }


class TechProduct(models.Model):
    """A product shown in the website's Technology section (admin-managed)."""
    name = models.CharField(max_length=200)
    tag = models.CharField(max_length=120, blank=True)          # e.g. "Consumer", "Govt & Enterprise"
    description = models.TextField(blank=True)
    image_url = models.CharField(max_length=500, blank=True)    # Cloudinary WebP
    cta_label = models.CharField(max_length=80, blank=True, default='Learn more')
    cta_url = models.CharField(max_length=500, blank=True, default='/contact')
    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'tech_products'
        ordering = ['order', 'id']

    def __str__(self):
        return self.name


class Brand(models.Model):
    """A masthead/brand shown in the website's 'One house, N mastheads' section."""
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)                  # the row blurb
    image_url = models.CharField(max_length=500, blank=True)    # logo (Cloudinary WebP)
    url = models.CharField(max_length=500, blank=True, default='/')  # where the row links
    domain = models.CharField(max_length=120, blank=True)       # e.g. "Geopolitics"
    color = models.CharField(max_length=20, blank=True, default='#FE7A00')  # accent colour
    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'brands'
        ordering = ['order', 'id']

    def __str__(self):
        return self.name


class SiteImage(models.Model):
    """A per-slot override for a website image (see site_image_slots.SLOTS).
    mode='manual' uses image_url; mode='auto' lets the website pull from a feed."""
    key = models.CharField(max_length=120, unique=True)
    image_url = models.CharField(max_length=500, blank=True)   # Cloudinary WebP override
    mode = models.CharField(max_length=8, default='manual')    # 'manual' | 'auto'
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'site_images'

    def __str__(self):
        return f"{self.key} ({self.mode})"


class OtpChallenge(models.Model):
    """A one-time code sent to an email address or phone number.

    The code itself is never stored, only a salted hash: a leaked database
    should not hand someone a working OTP. Every challenge carries its own
    expiry and attempt budget, so a guesser gets a handful of tries against a
    code that dies in minutes rather than unlimited tries forever.
    """
    CHANNEL_EMAIL = 'email'
    CHANNEL_WHATSAPP = 'whatsapp'
    CHANNEL_SMS = 'sms'
    CHANNEL_CHOICES = [
        (CHANNEL_EMAIL, 'Email'),
        (CHANNEL_WHATSAPP, 'WhatsApp'),
        (CHANNEL_SMS, 'SMS'),
    ]

    # What is being verified, and what for. `purpose` keeps a code issued for
    # one flow from being replayed in another.
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES)
    destination = models.CharField(max_length=254)      # email address or E.164 number
    purpose = models.CharField(max_length=40, default='verify')

    code_hash = models.CharField(max_length=64)
    attempts = models.IntegerField(default=0)
    max_attempts = models.IntegerField(default=5)

    sent_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    # Set once the caller has spent the successful verification, so a single
    # correct entry cannot be reused to authorise two different actions.
    consumed_at = models.DateTimeField(null=True, blank=True)

    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        db_table = 'otp_challenges'
        ordering = ['-sent_at']
        indexes = [
            models.Index(fields=['destination', 'purpose', '-sent_at']),
        ]

    def __str__(self):
        return f'{self.channel}:{self.destination} ({self.purpose})'


class TalentInstitution(models.Model):
    """An institution shown in "Our talent pool" on tiesverse.com/about.

    `has_transparency` is recorded at upload rather than assumed: the grid sits
    on a cream background, so a logo carrying its own white box is visible as a
    rectangle and the admin should say so before it ships.
    """
    name = models.CharField(max_length=180)
    logo_url = models.CharField(max_length=600, blank=True)
    has_transparency = models.BooleanField(default=True)
    position = models.IntegerField(default=0)
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'talent_institutions'
        ordering = ['position', 'id']

    def __str__(self):
        return self.name


class ContactMessage(models.Model):
    """A message sent from the contact form on tiesverse.com.

    Stored as well as emailed: an email can be missed, filtered or deleted, and
    an enquiry that reached us should still be findable a month later.
    """
    NEW, HANDLED = 'new', 'handled'
    STATUS_CHOICES = [(NEW, 'New'), (HANDLED, 'Handled')]

    name = models.CharField(max_length=160)
    email = models.EmailField(max_length=254)
    organisation = models.CharField(max_length=200, blank=True)
    message = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=NEW)
    # Whether the notification email actually went out. A message that saved but
    # failed to send is the case worth seeing in the admin.
    emailed = models.BooleanField(default=False)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'contact_messages'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} <{self.email}>'


class Podcast(models.Model):
    """One podcast episode, managed in the admin and served to tiesverse.com.

    The audio itself lives in R2; only its URL is stored here. `position` drives
    the order on the site — episodes are rarely published in the order you want
    them listed, and renumbering titles to reorder them is not editing.
    """
    title = models.CharField(max_length=250)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    episode_label = models.CharField(max_length=20, blank=True)   # 'EP.01'
    tag = models.CharField(max_length=60, blank=True)             # 'Strategy'
    description = models.TextField(blank=True)
    audio_url = models.CharField(max_length=600, blank=True)
    # Where the episode actually lives — a Spotify, YouTube or Apple link.
    # Publishing by link rather than by upload is how a podcast is normally
    # distributed: the episode is already hosted somewhere that handles
    # streaming, and a 45-minute recording is bigger than anything this
    # server should be asked to carry.
    listen_url = models.CharField(max_length=600, blank=True)
    cover_url = models.CharField(max_length=600, blank=True)
    # Seconds. Read from the file on upload; the site formats it for display, so
    # a stored "48 min" string can never drift from the actual recording.
    duration_seconds = models.IntegerField(default=0)
    published_at = models.DateField(null=True, blank=True)
    is_featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)
    position = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'podcasts'
        ordering = ['position', '-published_at', '-created_at']

    @property
    def platform(self):
        """Which service the listen link points at, for the button's wording."""
        u = (self.listen_url or '').lower()
        if 'spotify.' in u:
            return 'spotify'
        if 'youtube.' in u or 'youtu.be' in u:
            return 'youtube'
        if 'apple.' in u or 'podcasts.apple' in u:
            return 'apple'
        if u:
            return 'link'
        return ''

    @property
    def embed_url(self):
        """A player that can sit on our own page, when the platform offers one.

        Both YouTube and Spotify publish an embeddable player, so an episode can
        be listened to without leaving the site while the original link still
        takes anyone who prefers it to the platform itself. Anything else
        returns '' and is offered as a link only.
        """
        import re as _re
        u = (self.listen_url or '').strip()
        if not u:
            return ''

        # youtu.be/ID  |  youtube.com/watch?v=ID  |  /embed/ID  |  /live/ID
        m = _re.search(
            r'(?:youtu\.be/|youtube\.com/(?:watch\?(?:.*&)?v=|embed/|live/|shorts/))'
            r'([A-Za-z0-9_-]{11})', u)
        if m:
            return 'https://www.youtube-nocookie.com/embed/' + m.group(1)

        # open.spotify.com/episode/ID  ->  /embed/episode/ID
        m = _re.search(r'open\.spotify\.com/(episode|show)/([A-Za-z0-9]+)', u)
        if m:
            return 'https://open.spotify.com/embed/%s/%s' % (m.group(1), m.group(2))

        return ''

    def __str__(self):
        return self.title


class DataStore(models.Model):
    """A standalone data store ("database"/table) that any Tiesverse frontend can
    write to / read from via /api/data/v1/ using an origin-locked API key. Columns
    are typed and defined here in the admin; the API validates against them."""
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    # [{key,label,type,required}]; file columns may add
    # {kinds:[image|pdf|doc|sheet], max_mb, max_px, multiple}
    columns = models.JSONField(default=list, blank=True)
    # An optional receipt sent to whoever submitted a record: which column holds
    # their address, and the words of the mail. Empty means no mail, which is
    # what every store did before this existed. Rendered through the same
    # branded layout as every other transactional mail, so a form built on the
    # Data API confirms in the house format instead of going silent.
    notify = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_by_user = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='data_stores',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'data_stores'
        ordering = ['-updated_at']

    def save(self, *args, **kwargs):
        if not self.slug:
            base = _slugify(self.name) or 'store'
            slug, i = base, 2
            while DataStore.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f'{base}-{i}'; i += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class DataApiKey(models.Model):
    """Origin-locked API key for a DataStore. Only the sha256 hash is stored;
    the full key is shown once. Submit keys write, read keys read."""
    SCOPE_SUBMIT = 'submit'
    SCOPE_READ = 'read'
    # Server-side only: reads AND updates existing records. An approval workflow
    # needs to change a record after the fact, which submit/read cannot do. Never
    # put one of these in a browser — it can rewrite any record in the store.
    SCOPE_ADMIN = 'admin'
    SCOPE_CHOICES = [
        (SCOPE_SUBMIT, 'Write only (POST)'),
        (SCOPE_READ, 'Read only (GET)'),
        (SCOPE_ADMIN, 'Server-side: read + update records'),
    ]

    store = models.ForeignKey(DataStore, on_delete=models.CASCADE, related_name='api_keys')
    label = models.CharField(max_length=120, blank=True)
    scope = models.CharField(max_length=10, choices=SCOPE_CHOICES, default=SCOPE_SUBMIT)
    key_id = models.CharField(max_length=32, unique=True)
    key_hash = models.CharField(max_length=64)
    allowed_origins = models.JSONField(default=list, blank=True)   # ['https://x.com']; empty = blocked
    expires_at = models.DateTimeField(null=True, blank=True)
    single_use = models.BooleanField(default=False)
    used_at = models.DateTimeField(null=True, blank=True)
    records_count = models.IntegerField(default=0)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_by_user = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True, db_constraint=False,
        related_name='data_api_keys',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'data_api_keys'
        ordering = ['-created_at']

    @staticmethod
    def _hash(raw):
        import hashlib
        return hashlib.sha256((raw or '').encode()).hexdigest()

    @classmethod
    def issue(cls, store, scope, **kwargs):
        """Create a key; returns (obj, full_key). full_key is shown once only."""
        import secrets
        prefix = {cls.SCOPE_SUBMIT: 'tvk_wr', cls.SCOPE_READ: 'tvk_rd'}.get(scope, 'tvk_ad')
        key_id = f'{prefix}_{secrets.token_hex(5)}'
        secret = secrets.token_urlsafe(32)
        full = f'{key_id}.{secret}'
        obj = cls.objects.create(store=store, scope=scope, key_id=key_id, key_hash=cls._hash(full), **kwargs)
        return obj, full

    @property
    def status(self):
        from django.utils import timezone
        if self.revoked_at:
            return 'revoked'
        if self.expires_at and timezone.now() >= self.expires_at:
            return 'expired'
        if self.single_use and self.used_at:
            return 'used'
        return 'active'

    def matches(self, raw):
        import secrets
        return bool(raw) and secrets.compare_digest(self.key_hash, self._hash(raw))

    def origin_allowed(self, origin):
        if not origin:
            return False
        origins = self.allowed_origins or []
        if not origins:
            return False
        if '*' in origins:
            return True
        from urllib.parse import urlparse
        try:
            host = urlparse(origin).netloc.lower() or origin.lower()
        except Exception:  # noqa: BLE001
            host = origin.lower()
        for allowed in origins:
            a = str(allowed).strip().lower()
            try:
                a_host = urlparse(a).netloc or a
            except Exception:  # noqa: BLE001
                a_host = a
            if host == a_host.lower():
                return True
        return False


class DataRecord(models.Model):
    """One row written to a DataStore via the API."""
    store = models.ForeignKey(DataStore, on_delete=models.CASCADE, related_name='records')
    data = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'data_records'
        ordering = ['-created_at']

    def __str__(self):
        return f"Record {self.pk} in {self.store_id}"


class DataSequence(models.Model):
    """A named counter per store, incremented atomically.

    Registration numbers must be unique and gapless-ish. Deriving one from
    "how many records exist" races under concurrent submissions — two writers
    read the same count and issue the same number. A row that is locked and
    incremented in a transaction cannot do that.
    """
    store = models.ForeignKey(DataStore, on_delete=models.CASCADE, related_name='sequences')
    name = models.CharField(max_length=40)
    value = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'data_sequences'
        constraints = [
            models.UniqueConstraint(fields=['store', 'name'], name='uniq_data_sequence_per_store'),
        ]

    def __str__(self):
        return f"{self.store_id}:{self.name}={self.value}"


# ── MediaPost (tiesverse.com /media showcase) ─────────────────────────────────
class MediaPost(models.Model):
    """An image-based work post on the website's Media page.

    No body text by design: a post is a title, a few tags and 2-5 images that
    the page lays out row-by-row (Dorst & Lesser style, on the site's white
    ground). Images are Cloudinary URLs from the admin uploader.
    """
    title = models.CharField(max_length=255)
    tags = models.JSONField(default=list, blank=True)     # ['BRANDING', 'REELS']
    images = models.JSONField(default=list, blank=True)   # [url, ...]
    # Optional destination. Set it and the whole row becomes a link (YouTube,
    # Instagram, an article); leave it blank and the row expands its gallery
    # in place instead.
    link = models.URLField(max_length=500, blank=True)
    order = models.IntegerField(default=0)                # lower shows first
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'media_posts'
        ordering = ['order', '-created_at']

    def __str__(self):
        return self.title


class ResearchPage(models.Model):
    """The whole tiesverse.com/research page as one editable document.

    The page is a single bounded layout (hero, photo, statement, areas,
    publications), so unlike MediaPost there is nothing to gain from a row per
    item: one JSON blob, one save, one public fetch. The website ships its own
    default copy and only overrides what the admin has actually filled in.
    """
    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'research_page'

    def __str__(self):
        return f'Research page (updated {self.updated_at:%Y-%m-%d})'


class ResearchReport(models.Model):
    """A full research report on tiesverse.com/research/<slug>.

    Blocks are the parsed document (see gdoc_import): h2/h3 sections,
    paragraphs, tables, images and references, in reading order. The report
    reader renders them and builds its contents rail from the h2 blocks.
    """
    slug = models.SlugField(max_length=220, unique=True)
    title = models.CharField(max_length=300)
    eyebrow = models.CharField(max_length=200, blank=True)   # 'A Report by ...'
    dek = models.TextField(blank=True)                       # one-line standfirst
    kind = models.CharField(max_length=40, default='Report')
    date_label = models.CharField(max_length=60, blank=True) # 'August 2026'
    cover_url = models.URLField(max_length=500, blank=True)
    source_url = models.URLField(max_length=500, blank=True) # the Google Doc it came from
    blocks = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'research_reports'
        ordering = ['order', '-created_at']

    def __str__(self):
        return self.title


# ── Blogs ─────────────────────────────────────────────────────────────────────
# Written by members in the admin, published on tiesverse.com (and, when tagged
# "iwt", on the IWT Dialogue site). Same block format as ResearchReport so the
# website's reader renders both. Lives in turso_db like the rest of this app.
from django.conf import settings as _dj_settings


class BlogPost(models.Model):
    STATUS_CHOICES = [('draft', 'Draft'), ('published', 'Published')]

    slug = models.SlugField(max_length=220, unique=True)
    title = models.CharField(max_length=300)
    dek = models.TextField(blank=True)                        # one-line standfirst
    cover_url = models.URLField(max_length=500, blank=True)
    blocks = models.JSONField(default=list, blank=True)
    tags = models.JSONField(default=list, blank=True)         # ['iwt', 'geopolitics', ...]
    # Addresses this post answered to before a rename; the public detail
    # endpoint still resolves them so a link already shared keeps working.
    former_slugs = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='draft', db_index=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # The author is a member; the name and role are copied at creation so the
    # public page never has to join across to the HR record.
    author_member = models.ForeignKey(
        'career_app.OnboardingSubmission', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='blog_posts')
    author_name = models.CharField(max_length=200, blank=True)
    author_role = models.CharField(max_length=200, blank=True)
    # Public URL of the author's headshot: a team member's panel avatar, or a
    # photo uploaded for a writer who is not on the team.
    author_photo_url = models.URLField(max_length=500, blank=True)
    created_by_user = models.ForeignKey(
        _dj_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+')

    seo_title = models.CharField(max_length=200, blank=True)
    seo_description = models.CharField(max_length=320, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'blog_posts'
        ordering = ['-published_at', '-created_at']

    def __str__(self):
        return f'{self.title} [{self.status}]'


class BlogAccess(models.Model):
    """A member, outside Advisory, whom a superuser has allowed to write blogs."""
    member = models.OneToOneField(
        'career_app.OnboardingSubmission', on_delete=models.CASCADE, related_name='blog_access')
    granted_by_user = models.ForeignKey(
        _dj_settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        db_constraint=False, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'blog_access'

    def __str__(self):
        return f'blog access: member {self.member_id}'


class EventGalleryPhoto(models.Model):
    """A compressed event photograph and its public presentation metadata."""

    STORAGE_CHOICES = [('local', 'Local'), ('cloudinary', 'Cloudinary')]

    event_slug = models.SlugField(max_length=120, db_index=True)
    asset_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    original_filename = models.CharField(max_length=255)
    caption = models.CharField(max_length=400, blank=True)
    alt_text = models.CharField(max_length=400, blank=True)
    storage_backend = models.CharField(max_length=20, choices=STORAGE_CHOICES)
    image_key = models.CharField(max_length=500)
    thumbnail_key = models.CharField(max_length=500)
    image_url = models.URLField(max_length=1000, blank=True)
    thumbnail_url = models.URLField(max_length=1000, blank=True)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    original_bytes = models.PositiveBigIntegerField(default=0)
    image_bytes = models.PositiveBigIntegerField(default=0)
    thumbnail_bytes = models.PositiveBigIntegerField(default=0)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    is_visible = models.BooleanField(default=True, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'event_gallery_photos'
        ordering = ['sort_order', 'id']
        indexes = [
            models.Index(fields=['event_slug', 'is_visible', 'sort_order'],
                         name='gallery_public_order'),
        ]

    def __str__(self):
        return f'{self.event_slug}: {self.original_filename}'
