"""
The dashboard's "Invoice Pending for Approval" panel renders one row per task.

Before this change each row showed step_name on the first line and
group_name on the second -- and for the split step those are the same string,
so eight queued invoices rendered as eight identical-looking rows with nothing
naming the invoice. get_my_pending_tasks now carries the vendor and the amount
so the panel can identify each one.
"""
import pytest

from apps.core.models import Organization, ScopeNode, NodeType
from apps.users.models import User
from apps.access.models import Role
from apps.invoices.models import Invoice, InvoiceStatus
from apps.vendors.models import Vendor
from apps.dashboard.selectors import get_my_pending_tasks
from apps.workflow.models import (
    WorkflowTemplate, WorkflowTemplateVersion, StepGroup, WorkflowStep,
    WorkflowInstance, WorkflowInstanceGroup, WorkflowInstanceStep,
    VersionStatus, InstanceStatus, GroupStatus, StepStatus, AssignmentState,
    ScopeResolutionPolicy, StepKind, ParallelMode, RejectionAction,
)


@pytest.fixture
def org(db):
    return Organization.objects.create(name="Dash Org", code="dash-org")


@pytest.fixture
def entity(org):
    return ScopeNode.objects.create(
        org=org, parent=None, name="Marketing", code="mkt",
        node_type=NodeType.COMPANY, path="/dash-org/mkt", depth=0,
    )


@pytest.fixture
def approver(db):
    return User.objects.create_user(email="approver@dash.com", password="pass")


@pytest.fixture
def vendor(org, entity):
    return Vendor.objects.create(org=org, vendor_name="MW Events Pvt Ltd", scope_node=entity)


def _task_for(invoice, user, entity, step_name="Runtime Split Allocation"):
    """Build the minimum workflow rows that make one actionable task."""
    org = entity.org
    template = WorkflowTemplate.objects.create(
        name="WF", code=f"wf-{invoice.pk}", module="invoice",
        scope_node=entity, is_active=True, created_by=user,
    )
    version = WorkflowTemplateVersion.objects.create(
        template=template, version_number=1, status=VersionStatus.PUBLISHED,
    )
    # group_name and step_name deliberately identical: that is the real shape
    # of the split step, and the reason the old rows were unreadable.
    group = StepGroup.objects.create(
        template_version=version, name=step_name, display_order=0,
        parallel_mode=ParallelMode.SINGLE, on_rejection_action=RejectionAction.TERMINATE,
    )
    role = Role.objects.create(org=org, name=f"R{invoice.pk}", code=f"r{invoice.pk}")
    step = WorkflowStep.objects.create(
        group=group, name=step_name, required_role=role,
        scope_resolution_policy=ScopeResolutionPolicy.SUBJECT_NODE,
        display_order=0, step_kind=StepKind.NORMAL_APPROVAL,
    )
    instance = WorkflowInstance.objects.create(
        template_version=version, subject_type="invoice", subject_id=invoice.pk,
        subject_scope_node=entity, status=InstanceStatus.ACTIVE, started_by=user,
    )
    igroup = WorkflowInstanceGroup.objects.create(
        instance=instance, step_group=group, display_order=0,
        status=GroupStatus.IN_PROGRESS,
    )
    instance.current_group = igroup
    instance.save(update_fields=["current_group"])
    return WorkflowInstanceStep.objects.create(
        instance_group=igroup, workflow_step=step, assigned_user=user,
        assignment_state=AssignmentState.ASSIGNED, status=StepStatus.WAITING,
    )


class TestPendingTaskRowsIdentifyTheInvoice:
    def test_row_carries_vendor_name_and_amount(self, entity, approver, vendor):
        inv = Invoice.objects.create(
            title="A2727A00009", amount="658392.00", currency="INR",
            scope_node=entity, created_by=approver, vendor=vendor,
            status=InvoiceStatus.IN_REVIEW,
        )
        _task_for(inv, approver, entity)

        rows = get_my_pending_tasks(approver)
        assert len(rows) == 1
        row = rows[0]
        assert row["vendor_name"] == "MW Events Pvt Ltd"
        assert row["invoice_amount"] == "658392.00"
        assert row["subject_id"] == inv.pk

    def test_row_still_carries_the_step_name(self, entity, approver, vendor):
        """The step name moves to the second line; it must not be dropped."""
        inv = Invoice.objects.create(
            title="X", amount="100.00", currency="INR", scope_node=entity,
            created_by=approver, vendor=vendor, status=InvoiceStatus.IN_REVIEW,
        )
        _task_for(inv, approver, entity)
        row = get_my_pending_tasks(approver)[0]
        assert row["step_name"] == "Runtime Split Allocation"
        assert row["group_name"] == "Runtime Split Allocation"

    def test_two_split_tasks_are_now_distinguishable(self, entity, approver, org):
        """The actual bug: two rows that used to render identically."""
        v1 = Vendor.objects.create(org=org, vendor_name="Vendor One", scope_node=entity)
        v2 = Vendor.objects.create(org=org, vendor_name="Vendor Two", scope_node=entity)
        for v, amt in ((v1, "1000.00"), (v2, "2000.00")):
            inv = Invoice.objects.create(
                title=f"inv-{v.vendor_name}", amount=amt, currency="INR",
                scope_node=entity, created_by=approver, vendor=v,
                status=InvoiceStatus.IN_REVIEW,
            )
            _task_for(inv, approver, entity)

        rows = get_my_pending_tasks(approver)
        assert len(rows) == 2
        # identical on the old fields ...
        assert len({r["step_name"] for r in rows}) == 1
        # ... and distinct on the new ones
        assert {r["vendor_name"] for r in rows} == {"Vendor One", "Vendor Two"}
        assert {r["invoice_amount"] for r in rows} == {"1000.00", "2000.00"}

    def test_invoice_without_vendor_yields_none_not_a_crash(self, entity, approver):
        inv = Invoice.objects.create(
            title="no vendor", amount="500.00", currency="INR", scope_node=entity,
            created_by=approver, status=InvoiceStatus.IN_REVIEW,
        )
        _task_for(inv, approver, entity)
        row = get_my_pending_tasks(approver)[0]
        assert row["vendor_name"] is None
        assert row["invoice_amount"] == "500.00"

    def test_deleted_invoice_does_not_break_the_panel(self, entity, approver, vendor):
        """An orphaned workflow (invoice deleted, workflow still ACTIVE) must
        not take the whole dashboard down -- that state exists in production."""
        inv = Invoice.objects.create(
            title="doomed", amount="700.00", currency="INR", scope_node=entity,
            created_by=approver, vendor=vendor, status=InvoiceStatus.IN_REVIEW,
        )
        _task_for(inv, approver, entity)
        Invoice.objects.filter(pk=inv.pk).delete()

        rows = get_my_pending_tasks(approver)
        assert len(rows) == 1
        assert rows[0]["vendor_name"] is None
        assert rows[0]["invoice_amount"] is None

    def test_no_extra_query_per_row(self, entity, approver, org, django_assert_num_queries):
        """The invoices are fetched in one query, not one per task."""
        for n in range(5):
            v = Vendor.objects.create(org=org, vendor_name=f"V{n}", scope_node=entity)
            inv = Invoice.objects.create(
                title=f"i{n}", amount=f"{n+1}00.00", currency="INR", scope_node=entity,
                created_by=approver, vendor=v, status=InvoiceStatus.IN_REVIEW,
            )
            _task_for(inv, approver, entity)

        # step tasks + branch tasks + the single invoice fetch
        with django_assert_num_queries(3):
            rows = get_my_pending_tasks(approver)
        assert len(rows) == 5
        assert all(r["vendor_name"] for r in rows)
