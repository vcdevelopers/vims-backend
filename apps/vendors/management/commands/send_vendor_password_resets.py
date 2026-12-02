"""
Management command: send_vendor_password_resets

Send a password reset email to every vendor portal user (VIMS point 9).

Usage:
    python manage.py send_vendor_password_resets --dry-run
    python manage.py send_vendor_password_resets
    python manage.py send_vendor_password_resets --vendor-id 12 --vendor-id 19
"""
from django.core.management.base import BaseCommand

from apps.vendors.services import send_password_reset_to_all_vendors


class Command(BaseCommand):
    help = "Send a password reset email to all vendor portal users."

    def add_arguments(self, parser):
        parser.add_argument(
            "--vendor-id",
            dest="vendor_ids",
            action="append",
            type=int,
            help="Restrict to this vendor (repeatable). Omit for all vendors.",
        )
        parser.add_argument(
            "--include-inactive",
            action="store_true",
            help="Also email deactivated portal users.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List who would be emailed without sending anything.",
        )

    def handle(self, *args, **options):
        result = send_password_reset_to_all_vendors(
            requested_by=None,
            vendor_ids=options.get("vendor_ids"),
            include_inactive=options.get("include_inactive", False),
            dry_run=options.get("dry_run", False),
        )

        if result["dry_run"]:
            self.stdout.write(self.style.WARNING("DRY RUN — no emails sent."))
            for row in result["recipients"]:
                self.stdout.write(f"  would email {row['email']} ({row['vendor_name']})")
        else:
            for row in result.get("sent_details", []):
                self.stdout.write(f"  sent to {row['email']} ({row['vendor_name']})")

        for row in result.get("skipped_details", []):
            self.stdout.write(self.style.WARNING(
                f"  skipped {row['vendor_name']}: {row['reason']}"
            ))
        for row in result.get("failed_details", []):
            self.stdout.write(self.style.ERROR(
                f"  FAILED {row['email']} ({row['vendor_name']}): {row['error']}"
            ))

        self.stdout.write(self.style.SUCCESS(
            f"recipients={result['total_recipients']} sent={result['sent']} "
            f"failed={result['failed']} skipped={result['skipped']}"
        ))
