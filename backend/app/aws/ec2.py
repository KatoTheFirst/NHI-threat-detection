"""Đọc EC2 instance trong một Region. Không ghi database."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.aws.access import aws_errors


@dataclass(frozen=True)
class InstanceRecord:
    arn: str
    account_id: str
    instance_id: str
    region: str
    observed_at: datetime
    state: str | None = None
    vpc_id: str | None = None
    subnet_id: str | None = None
    ip_addresses: dict[str, list[str]] = field(default_factory=dict)
    profile_arn: str | None = None
    profile_unique_id: str | None = None
    tags: dict[str, str] = field(default_factory=dict)


def _addresses(instance: dict) -> dict[str, list[str]]:
    private, public, ipv6 = set(), set(), set()
    private.add(instance.get("PrivateIpAddress"))
    public.add(instance.get("PublicIpAddress"))
    for interface in instance.get("NetworkInterfaces", []):
        for address in interface.get("PrivateIpAddresses", []):
            private.add(address.get("PrivateIpAddress"))
            public.add(address.get("Association", {}).get("PublicIp"))
        for address in interface.get("Ipv6Addresses", []):
            ipv6.add(address.get("Ipv6Address"))
    groups = {"private": private, "public": public, "ipv6": ipv6}
    return {name: sorted(filter(None, values)) for name, values in groups.items()}


def collect_instances(client, region: str, partition: str) -> list[InstanceRecord]:
    observed_at = datetime.now(UTC)
    records = []
    with aws_errors("ec2:DescribeInstances"):
        for page in client.get_paginator("describe_instances").paginate():
            for reservation in page.get("Reservations", []):
                owner = reservation["OwnerId"]
                for instance in reservation.get("Instances", []):
                    instance_id = instance["InstanceId"]
                    profile = instance.get("IamInstanceProfile", {})
                    records.append(
                        InstanceRecord(
                            arn=f"arn:{partition}:ec2:{region}:{owner}:instance/{instance_id}",
                            account_id=owner,
                            instance_id=instance_id,
                            region=region,
                            observed_at=observed_at,
                            state=instance.get("State", {}).get("Name"),
                            vpc_id=instance.get("VpcId"),
                            subnet_id=instance.get("SubnetId"),
                            ip_addresses=_addresses(instance),
                            profile_arn=profile.get("Arn"),
                            profile_unique_id=profile.get("Id"),
                            tags={tag["Key"]: tag["Value"] for tag in instance.get("Tags", [])},
                        )
                    )
    return records
