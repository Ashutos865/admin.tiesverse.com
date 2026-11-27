from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('webinar_app', '0008_webinarreminderschedule'),
        ('tiesverse_app', '0032_eventgalleryphoto'),
        ('career_app', '0047_contentaccess'),
    ]

    operations = [
        migrations.AddField(
            model_name='eventformquestion',
            name='city_event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='form_questions', to='tiesverse_app.event'),
        ),
        migrations.AddField(
            model_name='eventformquestion',
            name='registration_event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='form_questions', to='tiesverse_app.eventregistration'),
        ),
        migrations.AddField(
            model_name='eventformsection',
            name='city_event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='form_sections', to='tiesverse_app.event'),
        ),
        migrations.AddField(
            model_name='eventformsection',
            name='registration_event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='form_sections', to='tiesverse_app.eventregistration'),
        ),
        migrations.CreateModel(
            name='EventFormAccess',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('level', models.CharField(choices=[('owner', 'Owner'), ('editor', 'Editor'), ('viewer', 'Viewer')], max_length=10)),
                ('granted_by_user_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('review_reference', models.CharField(max_length=120)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('revoked_at', models.DateTimeField(blank=True, null=True)),
                ('city_event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='tiesverse_app.event')),
                ('member', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='career_app.onboardingsubmission')),
                ('registration_event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='tiesverse_app.eventregistration')),
            ],
            options={'db_table': 'event_form_access'},
        ),
        migrations.AddConstraint(
            model_name='eventformquestion',
            constraint=models.CheckConstraint(condition=models.Q(('city_event__isnull', True), _connector='OR', registration_event__isnull=True), name='question_one_event_target'),
        ),
        migrations.AddConstraint(
            model_name='eventformsection',
            constraint=models.CheckConstraint(condition=models.Q(('city_event__isnull', True), _connector='OR', registration_event__isnull=True), name='section_one_event_target'),
        ),
        migrations.AddConstraint(
            model_name='eventformaccess',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('city_event__isnull', False), ('registration_event__isnull', True)), models.Q(('city_event__isnull', True), ('registration_event__isnull', False)), _connector='OR'), name='access_exactly_one_event_target'),
        ),
        migrations.AddConstraint(
            model_name='eventformaccess',
            constraint=models.CheckConstraint(condition=models.Q(('level__in', ['owner', 'editor', 'viewer'])), name='access_known_level'),
        ),
        migrations.AddConstraint(
            model_name='eventformaccess',
            constraint=models.UniqueConstraint(condition=models.Q(('city_event__isnull', False)), fields=('member', 'city_event'), name='access_unique_city_member'),
        ),
        migrations.AddConstraint(
            model_name='eventformaccess',
            constraint=models.UniqueConstraint(condition=models.Q(('registration_event__isnull', False)), fields=('member', 'registration_event'), name='access_unique_registration_member'),
        ),
    ]
