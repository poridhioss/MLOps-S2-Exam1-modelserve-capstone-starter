"""
ModelServe — Pulumi Infrastructure (Option A: Single EC2)

Designed for Poridhi sandbox environment.
Uses provided sandbox AWS credentials directly.

Creates:
  - VPC with public subnet, internet gateway, route table
  - Security group (SSH:22, HTTP:80, API:8000, MLflow:5000,
    Prometheus:9090, Grafana:3000)
  - EC2 instance (t3.medium) with Docker + Docker Compose pre-installed
  - Elastic IP
  - ECR repository for the API Docker image
  - S3 bucket for MLflow artifacts
  - IAM role + instance profile for EC2 → ECR + S3 access

Teardown:
  pulumi destroy -y
"""

import pulumi
import pulumi_aws as aws
import json

# ─── Configuration ───────────────────────────────────────────────────────────

config = pulumi.Config()
project_name = "modelserve"
instance_type = config.get("instanceType") or "t3.medium"

# Common tags — exam requires Project: modelserve on ALL resources
common_tags = {
    "Project": "modelserve",
    "ManagedBy": "pulumi",
}

def tags_with_name(name: str) -> dict:
    """Merge common tags with a Name tag."""
    return {**common_tags, "Name": name}

# Get current region
current_region = aws.get_region()

# Ubuntu 22.04 LTS AMI
ubuntu_ami = aws.ec2.get_ami(
    most_recent=True,
    owners=["099720109477"],  # Canonical
    filters=[
        aws.ec2.GetAmiFilterArgs(
            name="name",
            values=["ubuntu/images/hvm-ssd/ubuntu-jammy-22.04-amd64-server-*"],
        ),
        aws.ec2.GetAmiFilterArgs(
            name="virtualization-type",
            values=["hvm"],
        ),
    ],
)

# ─── VPC ─────────────────────────────────────────────────────────────────────

vpc = aws.ec2.Vpc(
    f"{project_name}-vpc",
    cidr_block="10.0.0.0/16",
    enable_dns_hostnames=True,
    enable_dns_support=True,
    tags=tags_with_name(f"{project_name}-vpc"),
)

# Internet Gateway
igw = aws.ec2.InternetGateway(
    f"{project_name}-igw",
    vpc_id=vpc.id,
    tags=tags_with_name(f"{project_name}-igw"),
)

# Public Subnet
public_subnet = aws.ec2.Subnet(
    f"{project_name}-public-subnet",
    vpc_id=vpc.id,
    cidr_block="10.0.1.0/24",
    map_public_ip_on_launch=True,
    availability_zone=f"{current_region.name}a",
    tags=tags_with_name(f"{project_name}-public-subnet"),
)

# Route Table
route_table = aws.ec2.RouteTable(
    f"{project_name}-rt",
    vpc_id=vpc.id,
    routes=[
        aws.ec2.RouteTableRouteArgs(
            cidr_block="0.0.0.0/0",
            gateway_id=igw.id,
        ),
    ],
    tags=tags_with_name(f"{project_name}-rt"),
)

# Associate route table with subnet
aws.ec2.RouteTableAssociation(
    f"{project_name}-rta",
    subnet_id=public_subnet.id,
    route_table_id=route_table.id,
)

# ─── Security Group ─────────────────────────────────────────────────────────

security_group = aws.ec2.SecurityGroup(
    f"{project_name}-sg",
    vpc_id=vpc.id,
    description="ModelServe security group",
    ingress=[
        # SSH
        aws.ec2.SecurityGroupIngressArgs(
            protocol="tcp", from_port=22, to_port=22,
            cidr_blocks=["0.0.0.0/0"], description="SSH",
        ),
        # FastAPI
        aws.ec2.SecurityGroupIngressArgs(
            protocol="tcp", from_port=8000, to_port=8000,
            cidr_blocks=["0.0.0.0/0"], description="FastAPI",
        ),
        # MLflow
        aws.ec2.SecurityGroupIngressArgs(
            protocol="tcp", from_port=5000, to_port=5000,
            cidr_blocks=["0.0.0.0/0"], description="MLflow UI",
        ),
        # Grafana
        aws.ec2.SecurityGroupIngressArgs(
            protocol="tcp", from_port=3000, to_port=3000,
            cidr_blocks=["0.0.0.0/0"], description="Grafana",
        ),
        # Prometheus
        aws.ec2.SecurityGroupIngressArgs(
            protocol="tcp", from_port=9090, to_port=9090,
            cidr_blocks=["0.0.0.0/0"], description="Prometheus",
        ),
        # HTTP
        aws.ec2.SecurityGroupIngressArgs(
            protocol="tcp", from_port=80, to_port=80,
            cidr_blocks=["0.0.0.0/0"], description="HTTP",
        ),
    ],
    egress=[
        aws.ec2.SecurityGroupEgressArgs(
            protocol="-1", from_port=0, to_port=0,
            cidr_blocks=["0.0.0.0/0"], description="All outbound",
        ),
    ],
    tags=tags_with_name(f"{project_name}-sg"),
)

# ─── IAM Role for EC2 ───────────────────────────────────────────────────────

ec2_role = aws.iam.Role(
    f"{project_name}-ec2-role",
    assume_role_policy=json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Action": "sts:AssumeRole",
            "Effect": "Allow",
            "Principal": {"Service": "ec2.amazonaws.com"},
        }],
    }),
    tags=tags_with_name(f"{project_name}-ec2-role"),
)

# Inline policy for ECR + S3 access (avoids needing iam:AttachRolePolicy
# permission which some sandboxes restrict)
ec2_inline_policy = aws.iam.RolePolicy(
    f"{project_name}-ec2-inline-policy",
    role=ec2_role.id,
    policy=json.dumps({
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "ecr:GetAuthorizationToken",
                    "ecr:BatchCheckLayerAvailability",
                    "ecr:GetDownloadUrlForLayer",
                    "ecr:BatchGetImage",
                    "ecr:PutImage",
                    "ecr:InitiateLayerUpload",
                    "ecr:UploadLayerPart",
                    "ecr:CompleteLayerUpload",
                    "ecr:DescribeRepositories",
                    "ecr:ListImages",
                ],
                "Resource": "*",
            },
            {
                "Effect": "Allow",
                "Action": [
                    "s3:GetObject",
                    "s3:PutObject",
                    "s3:DeleteObject",
                    "s3:ListBucket",
                    "s3:GetBucketLocation",
                ],
                "Resource": [
                    "arn:aws:s3:::modelserve-*",
                    "arn:aws:s3:::modelserve-*/*",
                ],
            },
        ],
    }),
)

instance_profile = aws.iam.InstanceProfile(
    f"{project_name}-instance-profile",
    role=ec2_role.name,
)

# ─── ECR Repository ─────────────────────────────────────────────────────────

ecr_repo = aws.ecr.Repository(
    f"{project_name}-ecr",
    name=project_name,
    image_tag_mutability="MUTABLE",
    force_delete=True,
    image_scanning_configuration=aws.ecr.RepositoryImageScanningConfigurationArgs(
        scan_on_push=True,
    ),
    tags=tags_with_name(f"{project_name}-ecr"),
)

# ─── S3 Bucket (MLflow artifacts) ───────────────────────────────────────────

stack_name = pulumi.get_stack()
bucket_name = f"{project_name}-artifacts-{stack_name}"

artifacts_bucket = aws.s3.BucketV2(
    f"{project_name}-artifacts",
    bucket=bucket_name,
    force_destroy=True,
    tags=tags_with_name(f"{project_name}-artifacts"),
)

# ─── EC2 Instance ────────────────────────────────────────────────────────────

# User data script — installs Docker + Docker Compose on first boot
user_data = """#!/bin/bash
set -euxo pipefail
exec > /var/log/user-data.log 2>&1

echo "=== User data script started at $(date) ==="

# Update system
apt-get update -y
apt-get install -y ca-certificates curl gnupg lsb-release git unzip

# Install Docker via official script
curl -fsSL https://get.docker.com | sh
systemctl enable docker
systemctl start docker

# Install Docker Compose plugin
mkdir -p /usr/local/lib/docker/cli-plugins
COMPOSE_VERSION=$(curl -s https://api.github.com/repos/docker/compose/releases/latest | grep -oP '"tag_name": "\\K[^"]+')
curl -fsSL "https://github.com/docker/compose/releases/download/${COMPOSE_VERSION}/docker-compose-linux-x86_64" \\
    -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

# Add ubuntu user to docker group
usermod -aG docker ubuntu

# Install AWS CLI v2
curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "/tmp/awscliv2.zip"
cd /tmp && unzip -q awscliv2.zip && ./aws/install
cd /home/ubuntu

echo "=== User data script completed at $(date) ==="
"""

# Key pair
key_pair = aws.ec2.KeyPair(
    f"{project_name}-keypair",
    key_name=f"{project_name}-key",
    public_key=config.require("publicKey"),
    tags=tags_with_name(f"{project_name}-keypair"),
)

ec2_instance = aws.ec2.Instance(
    f"{project_name}-server",
    ami=ubuntu_ami.id,
    instance_type=instance_type,
    subnet_id=public_subnet.id,
    vpc_security_group_ids=[security_group.id],
    iam_instance_profile=instance_profile.name,
    key_name=key_pair.key_name,
    user_data=user_data,
    root_block_device=aws.ec2.InstanceRootBlockDeviceArgs(
        volume_size=30,
        volume_type="gp3",
    ),
    tags=tags_with_name(f"{project_name}-server"),
)

# Elastic IP
eip = aws.ec2.Eip(
    f"{project_name}-eip",
    instance=ec2_instance.id,
    domain="vpc",
    tags=tags_with_name(f"{project_name}-eip"),
)

# ─── Exports ─────────────────────────────────────────────────────────────────

pulumi.export("vpc_id", vpc.id)
pulumi.export("subnet_id", public_subnet.id)
pulumi.export("security_group_id", security_group.id)
pulumi.export("public_ip", eip.public_ip)
pulumi.export("ec2_instance_id", ec2_instance.id)
pulumi.export("ecr_repo_url", ecr_repo.repository_url)
pulumi.export("s3_bucket_name", artifacts_bucket.id)
pulumi.export("ssh_command", pulumi.Output.concat(
    "ssh -i ~/.ssh/modelserve-key ubuntu@", eip.public_ip
))