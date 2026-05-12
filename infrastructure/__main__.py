"""
ModelServe — Pulumi Infrastructure (Option A: Single EC2)

Creates:
  - VPC with public subnet, internet gateway, route table
  - Security group (SSH:22, HTTP:80, API:8000, MLflow:5000,
    Prometheus:9090, Grafana:3000)
  - EC2 instance (t3.medium) with Docker + Docker Compose pre-installed
  - Elastic IP
  - ECR repository for the API Docker image
  - S3 bucket for MLflow artifacts
  - IAM role + instance profile for EC2 → ECR + S3 access

Usage:
  cd infrastructure
  python -m venv venv && source venv/bin/activate
  pip install -r requirements.txt
  pulumi stack init dev
  pulumi config set aws:region ap-southeast-1
  pulumi up

Teardown:
  pulumi destroy -y
"""

import pulumi
import pulumi_aws as aws

# ─── Configuration ───────────────────────────────────────────────────────────

config = pulumi.Config()
project_name = "modelserve"
instance_type = config.get("instanceType") or "t3.medium"

# Ubuntu 22.04 LTS AMI — update for your region if needed
# This uses the AWS SSM parameter to get the latest Ubuntu AMI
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
    tags={"Name": f"{project_name}-vpc"},
)

# Internet Gateway
igw = aws.ec2.InternetGateway(
    f"{project_name}-igw",
    vpc_id=vpc.id,
    tags={"Name": f"{project_name}-igw"},
)

# Public Subnet
public_subnet = aws.ec2.Subnet(
    f"{project_name}-public-subnet",
    vpc_id=vpc.id,
    cidr_block="10.0.1.0/24",
    map_public_ip_on_launch=True,
    availability_zone=pulumi.Output.concat(aws.get_region().name, "a"),
    tags={"Name": f"{project_name}-public-subnet"},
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
    tags={"Name": f"{project_name}-rt"},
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
        # HTTP (optional, for reverse proxy)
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
    tags={"Name": f"{project_name}-sg"},
)

# ─── IAM Role for EC2 ───────────────────────────────────────────────────────

ec2_role = aws.iam.Role(
    f"{project_name}-ec2-role",
    assume_role_policy="""{
        "Version": "2012-10-17",
        "Statement": [{
            "Action": "sts:AssumeRole",
            "Effect": "Allow",
            "Principal": {"Service": "ec2.amazonaws.com"}
        }]
    }""",
    tags={"Name": f"{project_name}-ec2-role"},
)

# ECR access
aws.iam.RolePolicyAttachment(
    f"{project_name}-ecr-policy",
    role=ec2_role.name,
    policy_arn="arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly",
)

# S3 access
aws.iam.RolePolicyAttachment(
    f"{project_name}-s3-policy",
    role=ec2_role.name,
    policy_arn="arn:aws:iam::aws:policy/AmazonS3FullAccess",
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
    tags={"Name": f"{project_name}-ecr"},
)

# ─── S3 Bucket (MLflow artifacts) ───────────────────────────────────────────

artifacts_bucket = aws.s3.BucketV2(
    f"{project_name}-artifacts",
    bucket=f"{project_name}-mlflow-artifacts",
    force_destroy=True,
    tags={"Name": f"{project_name}-artifacts"},
)

# ─── EC2 Instance ────────────────────────────────────────────────────────────

# User data script — installs Docker + Docker Compose on first boot
user_data = """#!/bin/bash
set -euxo pipefail

# Update system
apt-get update -y
apt-get upgrade -y

# Install Docker
curl -fsSL https://get.docker.com | sh
systemctl enable docker
systemctl start docker

# Install Docker Compose plugin
mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
    -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

# Add ubuntu user to docker group
usermod -aG docker ubuntu

# Install AWS CLI v2
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "/tmp/awscliv2.zip"
cd /tmp && unzip -q awscliv2.zip && ./aws/install

echo "Bootstrap complete"
"""

# Key pair — you must create this manually or import an existing one
key_pair = aws.ec2.KeyPair(
    f"{project_name}-keypair",
    key_name=f"{project_name}-key",
    # IMPORTANT: Replace this with your actual public key
    public_key=config.require("publicKey"),
    tags={"Name": f"{project_name}-keypair"},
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
    tags={"Name": f"{project_name}-server"},
)

# Elastic IP
eip = aws.ec2.Eip(
    f"{project_name}-eip",
    instance=ec2_instance.id,
    domain="vpc",
    tags={"Name": f"{project_name}-eip"},
)

# ─── Exports ─────────────────────────────────────────────────────────────────

pulumi.export("vpc_id", vpc.id)
pulumi.export("public_ip", eip.public_ip)
pulumi.export("ec2_instance_id", ec2_instance.id)
pulumi.export("ecr_repo_url", ecr_repo.repository_url)
pulumi.export("s3_bucket_name", artifacts_bucket.id)
pulumi.export("ssh_command", pulumi.Output.concat(
    "ssh -i ~/.ssh/modelserve-key ubuntu@", eip.public_ip
))
