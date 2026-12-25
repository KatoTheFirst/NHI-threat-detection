import pytest
from sqlalchemy import select

from app.aws.ec2 import collect_instances
from app.aws.iam import collect_iam
from app.db.models import (
    Coverage,
    IamPolicySnapshot,
    Identity,
    InstanceProfileSnapshot,
    JobStatus,
    PolicyType,
    WorkloadSnapshot,
)
from app.inventory import collect_inventory
from app.repository import DatasetRepository
from tests.aws_fakes import (
    ACCOUNT,
    AWS_MANAGED_ARN,
    BOUNDARY_ARN,
    LOCAL_MANAGED_ARN,
    PROFILE_ARN,
    REGION,
    ROLE_ARN,
    ROLE_ID,
    add_ec2_pages,
    add_iam_pages,
    document,
    encoded,
    instance,
    managed_policy,
    profile,
    role_detail,
    stubbed,
)


def attached(*arns):
    return [{"PolicyName": arn.rsplit("/", 1)[1], "PolicyArn": arn} for arn in arns]


def test_iam_reads_every_policy_kind_across_pages():
    client, stubber = stubbed("iam")
    detail = role_detail(
        RolePolicyList=[{"PolicyName": "inline", "PolicyDocument": encoded("inline")}],
        AttachedManagedPolicies=attached(LOCAL_MANAGED_ARN, AWS_MANAGED_ARN),
        PermissionsBoundary={
            "PermissionsBoundaryType": "Policy",
            "PermissionsBoundaryArn": BOUNDARY_ARN,
        },
    )
    add_iam_pages(
        stubber,
        {"RoleDetailList": [detail]},  # policy nằm ở trang sau role
        {"Policies": [managed_policy(LOCAL_MANAGED_ARN), managed_policy(AWS_MANAGED_ARN, "v1")]},
        {"Policies": [managed_policy(BOUNDARY_ARN)]},
    )

    snapshot = collect_iam(client)

    stubber.assert_no_pending_responses()
    assert snapshot.observed_at.tzinfo is not None
    [role] = snapshot.roles
    assert (role.arn, role.unique_id, role.account_id) == (ROLE_ARN, ROLE_ID, ACCOUNT)
    found = {(p.policy_type, p.arn, p.version): p.document for p in role.policies}
    assert found == {
        (PolicyType.TRUST, None, None): document("trust"),
        (PolicyType.INLINE, None, None): document("inline"),
        (PolicyType.MANAGED, LOCAL_MANAGED_ARN, "v2"): document("v2"),
        (PolicyType.MANAGED, AWS_MANAGED_ARN, "v1"): document("v1"),
        (PolicyType.PERMISSIONS_BOUNDARY, BOUNDARY_ARN, "v2"): document("v2"),
    }
    assert [p.arn for p in snapshot.instance_profiles] == [PROFILE_ARN]


def test_policy_missing_from_listing_is_fetched_by_default_version():
    client, stubber = stubbed("iam")
    detail = role_detail(AttachedManagedPolicies=attached(LOCAL_MANAGED_ARN))
    add_iam_pages(stubber, {"RoleDetailList": [detail]})
    stubber.add_response(
        "get_policy", {"Policy": {"DefaultVersionId": "v7"}}, {"PolicyArn": LOCAL_MANAGED_ARN}
    )
    stubber.add_response(
        "get_policy_version",
        {"PolicyVersion": {"VersionId": "v7", "Document": encoded("v7")}},
        {"PolicyArn": LOCAL_MANAGED_ARN, "VersionId": "v7"},
    )
    policy = collect_iam(client).roles[0].policies[1]
    assert (policy.version, policy.document) == ("v7", document("v7"))


def test_ec2_reads_all_pages_and_fields():
    client, stubber = stubbed("ec2")
    first = instance(
        1,
        PrivateIpAddress="10.0.0.5",
        PublicIpAddress="192.0.2.5",
        Tags=[{"Key": "Name", "Value": "synthetic"}],
        NetworkInterfaces=[
            {
                "PrivateIpAddresses": [
                    {"PrivateIpAddress": "10.0.0.5", "Association": {"PublicIp": "192.0.2.5"}},
                    {"PrivateIpAddress": "10.0.0.6"},
                ],
                "Ipv6Addresses": [{"Ipv6Address": "2001:db8::1"}],
            }
        ],
    )
    add_ec2_pages(stubber, [first], [instance(2, profile_arn=None)])

    one, two = collect_instances(client, REGION, "aws")

    stubber.assert_no_pending_responses()
    assert one.arn == f"arn:aws:ec2:{REGION}:{ACCOUNT}:instance/{one.instance_id}"
    assert (one.vpc_id, one.subnet_id) == ("vpc-synthetic", "subnet-synthetic")
    assert one.ip_addresses == {
        "private": ["10.0.0.5", "10.0.0.6"],
        "public": ["192.0.2.5"],
        "ipv6": ["2001:db8::1"],
    }
    assert one.tags == {"Name": "synthetic"}
    assert one.profile_arn == PROFILE_ARN
    assert two.profile_arn is None


class FakeAws:
    """Tạo client stub theo (service, region) cho collect_inventory."""

    def __init__(self):
        self.clients = {}

    def stub(self, service, region=None):
        client, stubber = stubbed(service)
        self.clients[service, region] = client
        return stubber

    def __call__(self, service, region=None):
        return self.clients[service, region]


@pytest.fixture
def run(committed_dataset):
    session, dataset = committed_dataset

    def go(aws, regions=(REGION,)):
        job = collect_inventory(session, dataset, aws, "aws", list(regions))
        return job, DatasetRepository(session, dataset.id)

    return go


def rows(repository, model, job):
    query = select(model).where(model.collection_job_id == job.id)
    return list(repository.session.scalars(query))


def test_role_shared_by_many_instances_keeps_every_workload(run):
    aws = FakeAws()
    add_iam_pages(aws.stub("iam"), {"RoleDetailList": [role_detail()]})
    add_ec2_pages(aws.stub("ec2", REGION), [instance(1), instance(2)], [instance(3, None)])

    job, repository = run(aws)

    assert (job.status, job.coverage) == (JobStatus.SUCCEEDED, Coverage.COMPLETE)
    [snapshot] = rows(repository, InstanceProfileSnapshot, job)
    identity = repository.get(Identity, snapshot.identity_id)
    assert (identity.arn, identity.aws_unique_id) == (ROLE_ARN, ROLE_ID)
    workloads = repository.workloads_observed_with_role(identity.id, job.id)
    assert [w.arn[-1] for w in workloads] == ["1", "2"]
    assert job.details["instance_role_links"] == {"observed": 2, "no_instance_profile": 1}


def test_second_snapshot_adds_history_without_new_identities(run):
    for _ in range(2):
        aws = FakeAws()
        add_iam_pages(aws.stub("iam"), {"RoleDetailList": [role_detail()]})
        add_ec2_pages(aws.stub("ec2", REGION), [instance(1)])
        job, repository = run(aws)
    query = select(WorkloadSnapshot).where(WorkloadSnapshot.dataset_id == repository.dataset_id)
    snapshots = list(repository.session.scalars(query))
    assert len(snapshots) == 2
    assert len({(s.workload_id, s.identity_id) for s in snapshots}) == 1


@pytest.mark.parametrize(
    ("response", "link"),
    [
        (profile(), "observed"),
        (profile(roles=[]), "profile_without_role"),
        (profile(profile_id="AIPASYNTHETICEXAMPLE9"), "profile_id_mismatch"),
        (None, "profile_not_readable"),
    ],
)
def test_profile_not_in_listing_is_looked_up_and_never_guessed(run, response, link):
    aws = FakeAws()
    iam = aws.stub("iam")
    add_iam_pages(iam, {"RoleDetailList": [role_detail(InstanceProfileList=[])]})
    expected = {"InstanceProfileName": "reader-profile"}
    if response:
        iam.add_response("get_instance_profile", {"InstanceProfile": response}, expected)
    else:
        iam.add_client_error("get_instance_profile", "NoSuchEntity", expected_params=expected)
    add_ec2_pages(aws.stub("ec2", REGION), [instance(1), instance(2)])  # chỉ tra một lần

    job, repository = run(aws)

    snapshots = rows(repository, WorkloadSnapshot, job)
    assert {s.role_link for s in snapshots} == {link}
    assert all((s.identity_id is not None) == (link == "observed") for s in snapshots)


def test_failed_region_makes_coverage_partial(run):
    aws = FakeAws()
    add_iam_pages(aws.stub("iam"), {"RoleDetailList": [role_detail()]})
    aws.stub("ec2", REGION).add_client_error("describe_instances", "UnauthorizedOperation")
    add_ec2_pages(aws.stub("ec2", "eu-west-1"), [instance(1)])

    job, _ = run(aws, [REGION, "eu-west-1"])

    assert (job.status, job.coverage) == (JobStatus.PARTIAL, Coverage.PARTIAL)
    assert job.details["regions"] == {REGION: "UnauthorizedOperation", "eu-west-1": "ok"}


def test_unreadable_policy_is_kept_as_unknown(run):
    aws = FakeAws()
    iam = aws.stub("iam")
    detail = role_detail(AttachedManagedPolicies=attached(LOCAL_MANAGED_ARN))
    add_iam_pages(iam, {"RoleDetailList": [detail]})
    iam.add_client_error("get_policy", "AccessDenied")
    add_ec2_pages(aws.stub("ec2", REGION), [])

    job, repository = run(aws)

    policies = {p.policy_type: p for p in rows(repository, IamPolicySnapshot, job)}
    assert policies[PolicyType.TRUST].document == document("trust")
    assert policies[PolicyType.MANAGED].policy_arn == LOCAL_MANAGED_ARN
    assert policies[PolicyType.MANAGED].document is None
    assert job.coverage is Coverage.PARTIAL


def test_iam_failure_is_recorded_on_the_job(run):
    aws = FakeAws()
    aws.stub("iam").add_client_error("get_account_authorization_details", "AccessDenied")
    job, repository = run(aws)
    assert (job.status, job.error_code) == (JobStatus.FAILED, "AccessDenied")
    assert job.finished_at is not None
    assert rows(repository, IamPolicySnapshot, job) == []


def test_secret_looking_tags_are_redacted(run):
    aws = FakeAws()
    add_iam_pages(aws.stub("iam"), {"RoleDetailList": []})
    tags = [{"Key": "password", "Value": "SENSITIVE"}, {"Key": "team", "Value": "synthetic"}]
    add_ec2_pages(aws.stub("ec2", REGION), [instance(1, None, Tags=tags)])
    job, repository = run(aws)
    [snapshot] = rows(repository, WorkloadSnapshot, job)
    assert snapshot.tags == {"password": "[REDACTED]", "team": "synthetic"}
