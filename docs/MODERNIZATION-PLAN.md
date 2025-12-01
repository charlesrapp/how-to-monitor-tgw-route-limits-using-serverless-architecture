# Transit Gateway Route Monitoring - Modernization Action Plan

## Quick Start: Minimum Viable Updates

If you need to deploy this solution **today**, make these 3 critical changes:

### 1. Update Python Runtime (5 minutes)
```yaml
# In TGWRouteMonitoring.yaml, change all Lambda runtimes:
Runtime: python3.13  # Line 308, 320, 332
```

### 2. Fix Hardcoded Region (10 minutes)
```python
# In all 3 Lambda functions, replace:
dynamodb = boto3.client('dynamodb', region_name='us-west-2')

# With:
dynamodb = boto3.client('dynamodb', region_name=os.environ.get('AWS_REGION'))
```

### 3. Add CloudFormation Parameter (5 minutes)
```yaml
# Add to Parameters section:
DynamoDBRegion:
  Description: Region for DynamoDB tables
  Type: String
  Default: !Ref AWS::Region

# Add to Lambda Environment Variables:
Environment:
  Variables:
    AWS_REGION: !Ref DynamoDBRegion
```

**Total Time: 20 minutes** → Solution is now 2025-compatible for basic use.

---

## Detailed Modernization Tasks

### Phase 1: Critical Fixes (Priority: HIGH)

#### Task 1.1: Upgrade Python Runtime
**File:** `/TGWRouteMonitoring.yaml`  
**Lines:** 308, 320, 332  
**Change:**
```yaml
Runtime: python3.13
```

**Testing:**
- Deploy to test environment
- Verify all Lambda functions execute successfully
- Check CloudWatch Logs for errors

---

#### Task 1.2: Remove Python 2 Compatibility
**Files:** All 3 Lambda functions  
**Change:** Remove first line from each file:
```python
# DELETE THIS LINE:
from __future__ import print_function
```

**Files to update:**
- `/init_lambda_function.py` (line 3)
- `/update_lambda_function.py` (line 3)
- `/put_metric_lambda_function.py` (line 3)

---

#### Task 1.3: Fix Hardcoded Region
**Files:** All 3 Lambda functions  
**Current code:**
```python
dynamodb = boto3.client('dynamodb', region_name='us-west-2')
```

**New code:**
```python
dynamodb = boto3.client('dynamodb', region_name=os.environ.get('AWS_REGION'))
```

**CloudFormation changes:**
```yaml
# Add to each Lambda function's Environment section:
Environment:
  Variables:
    AWS_REGION: !Ref AWS::Region
    # ... existing variables
```

**Files to update:**
- `/init_lambda_function.py` (line 13)
- `/update_lambda_function.py` (line 9)
- `/put_metric_lambda_function.py` (line 9)

---

#### Task 1.4: Add Error Handling
**Example for init_lambda_function.py:**

```python
def lambda_handler(event, context):
    try:
        response = ec2.describe_transit_gateway_route_tables()
        print(f"Found {len(response['TransitGatewayRouteTables'])} route tables")
        
        for i in range(len(response['TransitGatewayRouteTables'])):
            try:
                process_route_table(response['TransitGatewayRouteTables'][i])
            except Exception as e:
                print(f"Error processing route table {i}: {str(e)}")
                continue
                
        return {
            'statusCode': 200,
            'body': json.dumps('Successfully processed route tables')
        }
        
    except Exception as e:
        print(f"Fatal error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps(f'Error: {str(e)}')
        }
```

Apply similar pattern to all Lambda functions.

---

### Phase 2: Security Improvements (Priority: HIGH)

#### Task 2.1: Scope IAM Permissions
**File:** `/TGWRouteMonitoring.yaml`

**Current (lines 180-185):**
```yaml
- Effect: Allow
  Action:
    - ec2:DescribeTransitGatewayAttachments 
    - ec2:DescribeTransitGatewayRouteTables
    - ec2:DescribeTransitGateways
    - ec2:ExportTransitGatewayRoutes
  Resource: "*"
```

**Improved:**
```yaml
- Effect: Allow
  Action:
    - ec2:DescribeTransitGatewayAttachments 
    - ec2:DescribeTransitGatewayRouteTables
    - ec2:DescribeTransitGateways
  Resource: 
    - !Sub "arn:aws:ec2:${AWS::Region}:${AWS::AccountId}:transit-gateway/*"
    - !Sub "arn:aws:ec2:${AWS::Region}:${AWS::AccountId}:transit-gateway-attachment/*"
    - !Sub "arn:aws:ec2:${AWS::Region}:${AWS::AccountId}:transit-gateway-route-table/*"
- Effect: Allow
  Action:
    - ec2:ExportTransitGatewayRoutes
  Resource: "*"  # This requires wildcard per AWS documentation
```

---

#### Task 2.2: Add S3 Bucket Encryption
**File:** `/TGWRouteMonitoring.yaml`

**Add new resource:**
```yaml
TGWRoutesExportBucket:
  Type: AWS::S3::Bucket
  Properties:
    BucketName: !Ref S3BucketForTGWRoutesExport
    BucketEncryption:
      ServerSideEncryptionConfiguration:
        - ServerSideEncryptionByDefault:
            SSEAlgorithm: AES256
    VersioningConfiguration:
      Status: Enabled
    PublicAccessBlockConfiguration:
      BlockPublicAcls: true
      BlockPublicPolicy: true
      IgnorePublicAcls: true
      RestrictPublicBuckets: true
    LifecycleConfiguration:
      Rules:
        - Id: DeleteOldExports
          Status: Enabled
          ExpirationInDays: 7
```

---

#### Task 2.3: Add CloudWatch Logs Retention
**File:** `/TGWRouteMonitoring.yaml`

**Add after each Lambda function:**
```yaml
InitLambdaLogGroup:
  Type: AWS::Logs::LogGroup
  Properties:
    LogGroupName: !Sub "/aws/lambda/${InitLambdaFunction}"
    RetentionInDays: 30

UpdateLambdaLogGroup:
  Type: AWS::Logs::LogGroup
  Properties:
    LogGroupName: !Sub "/aws/lambda/${UpdateLambdaFunction}"
    RetentionInDays: 30

PutMetricLambdaLogGroup:
  Type: AWS::Logs::LogGroup
  Properties:
    LogGroupName: !Sub "/aws/lambda/${PutMetricLambdaFunction}"
    RetentionInDays: 30
```

---

#### Task 2.4: Enable DynamoDB Point-in-Time Recovery
**File:** `/TGWRouteMonitoring.yaml`

**Add to both DynamoDB tables:**
```yaml
RoutesDDBTableOut:
  Type: AWS::DynamoDB::Table
  Properties:
    # ... existing properties
    PointInTimeRecoverySpecification:
      PointInTimeRecoveryEnabled: true
```

---

### Phase 3: Architecture Improvements (Priority: MEDIUM)

#### Task 3.1: Migrate to DynamoDB On-Demand
**File:** `/TGWRouteMonitoring.yaml`

**Replace provisioned capacity:**
```yaml
RoutesDDBTableOut:
  Type: AWS::DynamoDB::Table
  Properties:
    # ... existing AttributeDefinitions and KeySchema
    BillingMode: PAY_PER_REQUEST  # Add this
    # DELETE: ProvisionedThroughput section
```

**Remove these resources:**
- `WriteCapacityScalableTargetOut`
- `WriteCapacityScalableTargetIn`
- `ScalingRole`
- `WriteScalingPolicyOut`
- `WriteScalingPolicyIn`

**Estimated savings:** 20-40% on DynamoDB costs

---

#### Task 3.2: Optimize DynamoDB Queries
**File:** `/put_metric_lambda_function.py`

**Current (inefficient scan):**
```python
In = dynamodb.scan(
    TableName=ddbtablein,
    FilterExpression='#75c00 = :75c00',
    ExpressionAttributeNames={'#75c00':'tgwAttachmentId'},
    ExpressionAttributeValues={':75c00': {'S':TransitGatewayAttachmentId}}
)
```

**Option 1: Add GSI**
```yaml
# In CloudFormation:
GlobalSecondaryIndexes:
  - IndexName: tgwAttachmentId-index
    KeySchema:
      - AttributeName: tgwAttachmentId
        KeyType: HASH
    Projection:
      ProjectionType: ALL
```

**Option 2: Maintain Aggregated Counts**
Create a separate DynamoDB table with pre-computed counts, updated by the update Lambda.

---

#### Task 3.3: Add X-Ray Tracing
**File:** `/TGWRouteMonitoring.yaml`

**Add to each Lambda function:**
```yaml
InitLambdaFunction:
  Type: AWS::Lambda::Function
  Properties:
    # ... existing properties
    TracingConfig:
      Mode: Active
```

**Update IAM roles:**
```yaml
- Effect: Allow
  Action:
    - xray:PutTraceSegments
    - xray:PutTelemetryRecords
  Resource: "*"
```

**Update Lambda code:**
```python
from aws_xray_sdk.core import xray_recorder
from aws_xray_sdk.core import patch_all

patch_all()

@xray_recorder.capture('process_route_table')
def process_route_table(route_table):
    # ... existing code
```

---

### Phase 4: Code Quality (Priority: MEDIUM)

#### Task 4.1: Add Type Hints
**Example refactor for init_lambda_function.py:**

```python
from typing import Dict, Any, List
import boto3
from boto3.dynamodb.types import TypeSerializer

def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Initialize DynamoDB tables with existing TGW routes."""
    try:
        route_tables = get_route_tables()
        for route_table in route_tables:
            process_route_table(route_table)
        return {'statusCode': 200, 'body': 'Success'}
    except Exception as e:
        return {'statusCode': 500, 'body': str(e)}

def get_route_tables() -> List[Dict[str, Any]]:
    """Retrieve all Transit Gateway route tables."""
    response = ec2.describe_transit_gateway_route_tables()
    return response['TransitGatewayRouteTables']

def process_route_table(route_table: Dict[str, Any]) -> None:
    """Process a single route table and update DynamoDB."""
    # ... implementation
```

---

#### Task 4.2: Add Integration Tests
**Create:** `/tests/test_integration.py`

```python
import pytest
import boto3
import os

@pytest.fixture
def lambda_client():
    return boto3.client('lambda', region_name=os.environ['AWS_REGION'])

@pytest.fixture
def dynamodb_client():
    return boto3.client('dynamodb', region_name=os.environ['AWS_REGION'])

def test_init_lambda_execution(lambda_client):
    """Test init Lambda function executes successfully."""
    response = lambda_client.invoke(
        FunctionName=os.environ['INIT_LAMBDA_ARN'],
        InvocationType='RequestResponse'
    )
    assert response['StatusCode'] == 200

def test_dynamodb_tables_exist(dynamodb_client):
    """Verify DynamoDB tables are created."""
    tables = dynamodb_client.list_tables()
    assert os.environ['DDB_TABLE_OUT'] in tables['TableNames']
    assert os.environ['DDB_TABLE_IN'] in tables['TableNames']

def test_route_monitoring_end_to_end(lambda_client, dynamodb_client):
    """Test complete route monitoring workflow."""
    # 1. Initialize tables
    lambda_client.invoke(
        FunctionName=os.environ['INIT_LAMBDA_ARN'],
        InvocationType='RequestResponse'
    )
    
    # 2. Verify routes in DynamoDB
    response = dynamodb_client.scan(
        TableName=os.environ['DDB_TABLE_OUT']
    )
    assert response['Count'] > 0
    
    # 3. Trigger metric push
    lambda_client.invoke(
        FunctionName=os.environ['PUT_METRIC_LAMBDA_ARN'],
        InvocationType='RequestResponse'
    )
```

**Create:** `/tests/conftest.py`
```python
import pytest
import os

@pytest.fixture(scope='session', autouse=True)
def setup_test_environment():
    """Set up test environment variables."""
    os.environ['AWS_REGION'] = 'us-east-1'
    os.environ['INIT_LAMBDA_ARN'] = 'arn:aws:lambda:...'
    # ... other environment variables
```

---

#### Task 4.3: Add Input Validation
**Example for update_lambda_function.py:**

```python
def validate_event(event: Dict[str, Any]) -> None:
    """Validate EventBridge event structure."""
    required_fields = ['detail', 'account']
    for field in required_fields:
        if field not in event:
            raise ValueError(f"Missing required field: {field}")
    
    if 'changeType' not in event['detail']:
        raise ValueError("Missing changeType in event detail")
    
    valid_change_types = ['TGW-ROUTE-INSTALLED', 'TGW-ROUTE-UNINSTALLED']
    if event['detail']['changeType'] not in valid_change_types:
        raise ValueError(f"Invalid changeType: {event['detail']['changeType']}")

def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    try:
        validate_event(event)
        # ... rest of handler
    except ValueError as e:
        print(f"Validation error: {str(e)}")
        return {'statusCode': 400, 'body': str(e)}
```

---

### Phase 5: Documentation (Priority: LOW)

#### Task 5.1: Update README
**File:** `/README.md`

Add sections:
- Prerequisites
- Deployment steps
- Configuration parameters
- Troubleshooting
- Cost estimation
- Architecture diagrams

#### Task 5.2: Create ADRs
**Create:** `/docs/adr/0001-use-dynamodb-for-route-storage.md`
**Create:** `/docs/adr/0002-use-eventbridge-for-route-changes.md`
**Create:** `/docs/adr/0003-migrate-to-on-demand-dynamodb.md`

#### Task 5.3: Add Deployment Guide
**Create:** `/docs/DEPLOYMENT.md`

Include:
- Step-by-step deployment instructions
- Parameter explanations
- Post-deployment verification
- Rollback procedures

---

## Testing Checklist

After each phase, verify:

- [ ] All Lambda functions execute without errors
- [ ] CloudWatch Logs show expected output
- [ ] DynamoDB tables contain route data
- [ ] CloudWatch metrics are published
- [ ] EventBridge rules trigger correctly
- [ ] S3 bucket contains route exports
- [ ] IAM permissions are sufficient
- [ ] No security vulnerabilities (run `cfn-nag`)
- [ ] Cost is within expected range

---

## Rollback Plan

If issues occur after deployment:

1. **Immediate rollback:**
   ```bash
   aws cloudformation update-stack \
     --stack-name TGWRouteMonitoring \
     --use-previous-template \
     --parameters UsePreviousValue=true
   ```

2. **Restore DynamoDB data:**
   - Use Point-in-Time Recovery (if enabled)
   - Or re-run init Lambda function

3. **Check CloudWatch Logs:**
   ```bash
   aws logs tail /aws/lambda/InitLambdaFunction --follow
   ```

---

## Success Metrics

Track these metrics to measure modernization success:

| Metric | Before | Target | Current |
|--------|--------|--------|---------|
| Python Version | 3.8 | 3.13 | - |
| Lambda Errors | - | <1% | - |
| DynamoDB Cost | $X | -30% | - |
| Code Coverage | 0% | >70% | - |
| Deployment Time | Manual | <5 min | - |
| Security Score | - | A+ | - |

---

## Next Steps

1. Review this plan with your team
2. Set up a test AWS account
3. Start with Phase 1 (Critical Fixes)
4. Deploy to test environment
5. Run integration tests
6. Deploy to production
7. Monitor for 1 week
8. Proceed to Phase 2

**Questions?** Review the audit document for detailed explanations of each issue.
