# Implementation Guide - Scaling to 5000+ Routes

## ⚠️ CRITICAL: Read This First

**DO NOT deploy the current code to production with 5000+ routes.**

The solution will:
- ❌ Timeout on every execution
- ❌ Cause DynamoDB throttling
- ❌ Cost $2,500+/month
- ❌ Fail to track routes correctly

**You MUST implement the fixes below first.**

---

## Quick Fix Checklist (24 hours)

- [ ] Add DynamoDB GSI for queries
- [ ] Create aggregated counts table
- [ ] Update Lambda code (3 functions)
- [ ] Increase Lambda timeout and memory
- [ ] Switch to On-Demand billing
- [ ] Deploy and test with 5000 routes
- [ ] Set up CloudWatch alarms

---

## Step-by-Step Implementation

### Step 1: Update CloudFormation Template (30 minutes)

#### 1.1 Add GSI to RoutesDDBTableIn

```yaml
RoutesDDBTableIn:
  Type: AWS::DynamoDB::Table
  Properties:
    AttributeDefinitions:
      - AttributeName: destinationCidrBlock
        AttributeType: S
      - AttributeName: resourceId
        AttributeType: S
      - AttributeName: tgwAttachmentId  # ADD THIS
        AttributeType: S
    KeySchema:
      - AttributeName: destinationCidrBlock
        KeyType: HASH
      - AttributeName: resourceId
        KeyType: RANGE
    BillingMode: PAY_PER_REQUEST  # CHANGE FROM ProvisionedThroughput
    GlobalSecondaryIndexes:  # ADD THIS SECTION
      - IndexName: tgwAttachmentId-index
        KeySchema:
          - AttributeName: tgwAttachmentId
            KeyType: HASH
        Projection:
          ProjectionType: KEYS_ONLY
    PointInTimeRecoverySpecification:  # ADD THIS
      PointInTimeRecoveryEnabled: true
```

#### 1.2 Add GSI to RoutesDDBTableOut

```yaml
RoutesDDBTableOut:
  Type: AWS::DynamoDB::Table
  Properties:
    AttributeDefinitions:
      - AttributeName: destinationCidrBlock
        AttributeType: S
      - AttributeName: transitGatewayRouteTableId
        AttributeType: S
      - AttributeName: transitGatewayId  # ADD THIS
        AttributeType: S
    KeySchema:
      - AttributeName: destinationCidrBlock
        KeyType: HASH
      - AttributeName: transitGatewayRouteTableId
        KeyType: RANGE
    BillingMode: PAY_PER_REQUEST  # CHANGE FROM ProvisionedThroughput
    GlobalSecondaryIndexes:  # ADD THIS SECTION
      - IndexName: transitGatewayId-index
        KeySchema:
          - AttributeName: transitGatewayId
            KeyType: HASH
        Projection:
          ProjectionType: KEYS_ONLY
    PointInTimeRecoverySpecification:  # ADD THIS
      PointInTimeRecoveryEnabled: true
```

#### 1.3 Create Aggregated Counts Table

```yaml
RouteCountsTable:
  Type: AWS::DynamoDB::Table
  Properties:
    TableName: !Sub "${AWS::StackName}-RouteAggregatedCounts"
    AttributeDefinitions:
      - AttributeName: metricKey
        AttributeType: S
    KeySchema:
      - AttributeName: metricKey
        KeyType: HASH
    BillingMode: PAY_PER_REQUEST
    PointInTimeRecoverySpecification:
      PointInTimeRecoveryEnabled: true
```

#### 1.4 Update Lambda Configurations

```yaml
InitLambdaFunction:
  Type: AWS::Lambda::Function
  Properties:
    # ... existing properties
    Runtime: python3.13  # UPDATE
    Timeout: 900  # UPDATE (15 minutes)
    MemorySize: 1024  # ADD
    Environment:
      Variables:
        AWS_REGION: !Ref AWS::Region  # ADD
        COUNTS_TABLE: !Ref RouteCountsTable  # ADD
        # ... existing variables

UpdateLambdaFunction:
  Type: AWS::Lambda::Function
  Properties:
    # ... existing properties
    Runtime: python3.13  # UPDATE
    Timeout: 300  # UPDATE (5 minutes)
    MemorySize: 512  # ADD
    Environment:
      Variables:
        AWS_REGION: !Ref AWS::Region  # ADD
        COUNTS_TABLE: !Ref RouteCountsTable  # ADD
        # ... existing variables

PutMetricLambdaFunction:
  Type: AWS::Lambda::Function
  Properties:
    # ... existing properties
    Runtime: python3.13  # UPDATE
    Timeout: 300  # UPDATE (5 minutes)
    MemorySize: 512  # ADD
    Environment:
      Variables:
        AWS_REGION: !Ref AWS::Region  # ADD
        COUNTS_TABLE: !Ref RouteCountsTable  # ADD
        # ... existing variables
```

#### 1.5 Remove Auto-Scaling Resources

```yaml
# DELETE these resources:
# - WriteCapacityScalableTargetOut
# - WriteCapacityScalableTargetIn
# - ScalingRole
# - WriteScalingPolicyOut
# - WriteScalingPolicyIn
```

#### 1.6 Update IAM Permissions

```yaml
UpdateLambdaExecutionRole:
  Type: AWS::IAM::Role
  Properties:
    # ... existing properties
    Policies:
      - PolicyName: lambdaBasicExecutionBotBlock
        PolicyDocument:
          Version: 2012-10-17
          Statement:
            # ... existing statements
            - Effect: Allow
              Action:
                - dynamodb:PutItem
                - dynamodb:DeleteItem
                - dynamodb:Query
                - dynamodb:UpdateItem  # ADD
              Resource:
                - !GetAtt RoutesDDBTableOut.Arn
                - !GetAtt RoutesDDBTableIn.Arn
                - !GetAtt RouteCountsTable.Arn  # ADD
                - !Sub "${RoutesDDBTableIn.Arn}/index/*"  # ADD
                - !Sub "${RoutesDDBTableOut.Arn}/index/*"  # ADD

PutMetricLambdaExecutionRole:
  Type: AWS::IAM::Role
  Properties:
    # ... existing properties
    Policies:
      - PolicyName: lambdaBasicExecutionBotBlock
        PolicyDocument:
          Version: 2012-10-17
          Statement:
            # ... existing statements
            - Effect: Allow
              Action:
                - dynamodb:Query  # CHANGE FROM Scan
                - dynamodb:GetItem  # ADD
              Resource:
                - !GetAtt RoutesDDBTableOut.Arn
                - !GetAtt RoutesDDBTableIn.Arn
                - !GetAtt RouteCountsTable.Arn  # ADD
                - !Sub "${RouteCountsTable.Arn}/index/*"  # ADD
```

---

### Step 2: Update put_metric_lambda_function.py (1 hour)

**Replace entire file with optimized version:**

```python
import json
import boto3
import os
from typing import Dict, Any

# Initialize clients
tgwregion = os.environ['tgwregion']
aws_region = os.environ.get('AWS_REGION', 'us-west-2')
dynamodb = boto3.client('dynamodb', region_name=aws_region)
ec2 = boto3.client('ec2', region_name=tgwregion)
cloudwatch = boto3.client('cloudwatch', region_name=aws_region)

counts_table = os.environ['COUNTS_TABLE']
ddbtableout = os.environ['ddbtableout']
ddbtablein = os.environ['ddbtablein']
namespace = os.environ['NameSpace']


def get_route_count_from_aggregated_table(metric_key: str) -> int:
    """Get pre-computed route count from aggregated table."""
    try:
        response = dynamodb.get_item(
            TableName=counts_table,
            Key={'metricKey': {'S': metric_key}}
        )
        if 'Item' in response:
            return int(response['Item']['routeCount']['N'])
        return 0
    except Exception as e:
        print(f"Error getting aggregated count for {metric_key}: {str(e)}")
        return 0


def get_route_count_with_query(attachment_id: str) -> int:
    """Get route count using GSI query (fallback if aggregated table not populated)."""
    try:
        response = dynamodb.query(
            TableName=ddbtablein,
            IndexName='tgwAttachmentId-index',
            KeyConditionExpression='tgwAttachmentId = :id',
            ExpressionAttributeValues={':id': {'S': attachment_id}},
            Select='COUNT'
        )
        return response['Count']
    except Exception as e:
        print(f"Error querying routes for {attachment_id}: {str(e)}")
        return 0


def get_total_routes_for_tgw(tgw_id: str) -> int:
    """Get total route count for TGW using GSI query."""
    try:
        response = dynamodb.query(
            TableName=ddbtableout,
            IndexName='transitGatewayId-index',
            KeyConditionExpression='transitGatewayId = :id',
            ExpressionAttributeValues={':id': {'S': tgw_id}},
            Select='COUNT'
        )
        return response['Count']
    except Exception as e:
        print(f"Error querying total routes for {tgw_id}: {str(e)}")
        return 0


def publish_metric(dimension_name: str, dimension_value: str, count: int):
    """Publish metric to CloudWatch."""
    try:
        cloudwatch.put_metric_data(
            MetricData=[{
                'MetricName': 'Routes',
                'Dimensions': [{'Name': dimension_name, 'Value': dimension_value}],
                'Unit': 'Count',
                'Value': count
            }],
            Namespace=namespace
        )
    except Exception as e:
        print(f"Error publishing metric {dimension_name}={dimension_value}: {str(e)}")


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Main handler - publishes route metrics to CloudWatch."""
    try:
        # Get all TGW attachments
        response = ec2.describe_transit_gateway_attachments()
        attachments = response['TransitGatewayAttachments']
        
        print(f"Processing {len(attachments)} attachments")
        
        # Track unique TGWs for total count
        tgw_totals = {}
        
        for attachment in attachments:
            attachment_id = attachment['TransitGatewayAttachmentId']
            route_table_id = attachment['Association']['TransitGatewayRouteTableId']
            resource_type = attachment['ResourceType']
            resource_id = attachment['ResourceId']
            tgw_id = attachment['TransitGatewayId']
            
            dimension_name = f"{resource_type}-{resource_id}"
            
            # Get incoming route count (routes TO TGW from attachment)
            metric_key_in = f"{attachment_id}:IN"
            count_in = get_route_count_from_aggregated_table(metric_key_in)
            if count_in == 0:  # Fallback to query if aggregated table not ready
                count_in = get_route_count_with_query(attachment_id)
            
            publish_metric(dimension_name, f"{dimension_name}-IN", count_in)
            print(f"{dimension_name}-IN: {count_in} routes")
            
            # Get outgoing route count (routes FROM TGW to attachment)
            # Query routes in route table, excluding routes from this attachment
            try:
                response_out = dynamodb.query(
                    TableName=ddbtableout,
                    KeyConditionExpression='transitGatewayRouteTableId = :rtid',
                    FilterExpression='tgwAttachmentId <> :aid AND routeState = :state',
                    ExpressionAttributeValues={
                        ':rtid': {'S': route_table_id},
                        ':aid': {'S': attachment_id},
                        ':state': {'S': 'active'}
                    },
                    Select='COUNT'
                )
                count_out = response_out['Count']
            except Exception as e:
                print(f"Error getting outgoing routes for {attachment_id}: {str(e)}")
                count_out = 0
            
            publish_metric(dimension_name, f"{dimension_name}-Out", count_out)
            print(f"{dimension_name}-Out: {count_out} routes")
            
            # Accumulate total for this TGW
            if tgw_id not in tgw_totals:
                tgw_totals[tgw_id] = 0
        
        # Publish total route count for each TGW
        for tgw_id in tgw_totals.keys():
            total_count = get_total_routes_for_tgw(tgw_id)
            publish_metric(f"{tgw_id}-Total", "Total", total_count)
            print(f"{tgw_id} Total: {total_count} routes")
        
        return {
            'statusCode': 200,
            'body': json.dumps(f'Successfully published metrics for {len(attachments)} attachments')
        }
        
    except Exception as e:
        print(f"Fatal error in lambda_handler: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps(f'Error: {str(e)}')
        }
```

---

### Step 3: Update update_lambda_function.py (1 hour)

**Add aggregated count updates:**

```python
import json
import boto3
import os
from typing import Dict, Any

# Initialize clients
tgwregion = os.environ['tgwregion']
aws_region = os.environ.get('AWS_REGION', 'us-west-2')
dynamodb = boto3.client('dynamodb', region_name=aws_region)

counts_table = os.environ['COUNTS_TABLE']
ddbtableout = os.environ['ddbtableout']
ddbtablein = os.environ['ddbtablein']


def update_aggregated_count(metric_key: str, delta: int):
    """Update aggregated route count."""
    try:
        dynamodb.update_item(
            TableName=counts_table,
            Key={'metricKey': {'S': metric_key}},
            UpdateExpression='ADD routeCount :delta',
            ExpressionAttributeValues={':delta': {'N': str(delta)}}
        )
    except Exception as e:
        print(f"Error updating aggregated count for {metric_key}: {str(e)}")


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Handle route install/uninstall events."""
    try:
        print(json.dumps(event))
        
        if event['detail']['changeType'] == 'TGW-ROUTE-UNINSTALLED':
            # ... existing delete logic ...
            
            # After successful delete, decrement aggregated count
            update_aggregated_count(f"{tgwAttachmentId}:IN", -1)
            
        else:  # TGW-ROUTE-INSTALLED
            # ... existing insert logic ...
            
            # After successful insert, increment aggregated count
            update_aggregated_count(f"{tgwAttachmentId}:IN", 1)
        
        return {
            'statusCode': 200,
            'body': json.dumps('Successfully processed route change')
        }
        
    except Exception as e:
        print(f"Fatal error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps(f'Error: {str(e)}')
        }
```

---

### Step 4: Update init_lambda_function.py (1 hour)

**Add batch operations and error handling:**

```python
import json
import boto3
import os
from typing import Dict, Any, List

# Initialize clients
tgwregion = os.environ['tgwregion']
aws_region = os.environ.get('AWS_REGION', 'us-west-2')
ec2 = boto3.client('ec2', region_name=tgwregion)
s3 = boto3.client('s3')
dynamodb = boto3.resource('dynamodb', region_name=aws_region)  # Use resource for batch_writer

s3bucket = os.environ['s3bucket']
ddbtableout = os.environ['ddbtableout']
ddbtablein = os.environ['ddbtablein']
counts_table = os.environ['COUNTS_TABLE']


def batch_write_routes(items: List[Dict], table_name: str):
    """Write routes in batches of 25."""
    table = dynamodb.Table(table_name)
    with table.batch_writer() as batch:
        for item in items:
            batch.put_item(Item=item)


def initialize_aggregated_counts():
    """Initialize aggregated counts table."""
    counts_table_resource = dynamodb.Table(counts_table)
    
    # Scan both tables and compute initial counts
    # This is OK for init function (runs once per hour)
    # ... implementation ...


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Initialize DynamoDB tables with existing TGW routes."""
    try:
        response = ec2.describe_transit_gateway_route_tables()
        route_tables = response['TransitGatewayRouteTables']
        
        print(f"Processing {len(route_tables)} route tables")
        
        for route_table in route_tables:
            try:
                process_route_table(route_table)
            except Exception as e:
                print(f"Error processing route table: {str(e)}")
                continue
        
        # Initialize aggregated counts
        initialize_aggregated_counts()
        
        return {
            'statusCode': 200,
            'body': json.dumps('Successfully initialized route tables')
        }
        
    except Exception as e:
        print(f"Fatal error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps(f'Error: {str(e)}')
        }
```

---

### Step 5: Deploy and Test (2 hours)

#### 5.1 Deploy CloudFormation Stack

```bash
# Package Lambda functions
zip init_lambda_function.py.zip init_lambda_function.py
zip update_lambda_function.py.zip update_lambda_function.py
zip put_metric_lambda_function.py.zip put_metric_lambda_function.py

# Upload to S3
aws s3 cp init_lambda_function.py.zip s3://YOUR-BUCKET/
aws s3 cp update_lambda_function.py.zip s3://YOUR-BUCKET/
aws s3 cp put_metric_lambda_function.py.zip s3://YOUR-BUCKET/

# Deploy stack
aws cloudformation update-stack \
  --stack-name TGWRouteMonitoring \
  --template-body file://TGWRouteMonitoring.yaml \
  --parameters \
    ParameterKey=S3BucketWithDeploymentPackage,ParameterValue=YOUR-BUCKET \
    ParameterKey=CloudWatchMetricNameSpace,ParameterValue=TGW/Routes \
    ParameterKey=TGWRegion,ParameterValue=us-east-1 \
    ParameterKey=S3BucketForTGWRoutesExport,ParameterValue=YOUR-EXPORT-BUCKET \
  --capabilities CAPABILITY_IAM

# Wait for completion
aws cloudformation wait stack-update-complete \
  --stack-name TGWRouteMonitoring
```

#### 5.2 Initialize Tables

```bash
# Manually invoke init Lambda
aws lambda invoke \
  --function-name TGWRouteMonitoring-InitLambdaFunction \
  --log-type Tail \
  --query 'LogResult' \
  --output text \
  response.json | base64 --decode

# Check for errors
cat response.json
```

#### 5.3 Verify Data

```bash
# Check route count in DynamoDB
aws dynamodb scan \
  --table-name TGWRouteMonitoring-RoutesDDBTableIn \
  --select COUNT

# Should return ~5000
```

#### 5.4 Test Metric Publishing

```bash
# Manually invoke put metric Lambda
aws lambda invoke \
  --function-name TGWRouteMonitoring-PutMetricLambdaFunction \
  --log-type Tail \
  response.json

# Check CloudWatch metrics
aws cloudwatch get-metric-statistics \
  --namespace TGW/Routes \
  --metric-name Routes \
  --start-time $(date -u -d '5 minutes ago' +%Y-%m-%dT%H:%M:%S) \
  --end-time $(date -u +%Y-%m-%dT%H:%M:%S) \
  --period 300 \
  --statistics Sum
```

---

### Step 6: Set Up Monitoring (30 minutes)

```bash
# Create CloudWatch alarm for high route count
aws cloudwatch put-metric-alarm \
  --alarm-name TGW-High-Route-Count \
  --alarm-description "Alert when route count exceeds 4500" \
  --metric-name Routes \
  --namespace TGW/Routes \
  --statistic Maximum \
  --period 300 \
  --evaluation-periods 2 \
  --threshold 4500 \
  --comparison-operator GreaterThanThreshold

# Create alarm for Lambda errors
aws cloudwatch put-metric-alarm \
  --alarm-name TGW-Lambda-Errors \
  --alarm-description "Alert on Lambda errors" \
  --metric-name Errors \
  --namespace AWS/Lambda \
  --statistic Sum \
  --period 300 \
  --evaluation-periods 1 \
  --threshold 5 \
  --comparison-operator GreaterThanThreshold
```

---

## Validation Checklist

- [ ] CloudFormation stack deployed successfully
- [ ] All 3 Lambda functions exist
- [ ] DynamoDB tables have GSIs
- [ ] Init Lambda completes in <15 minutes
- [ ] Put Metric Lambda completes in <5 minutes
- [ ] ~5000 routes in DynamoDB tables
- [ ] CloudWatch metrics published
- [ ] No throttling errors in CloudWatch Logs
- [ ] Monthly cost estimate <$200

---

## Troubleshooting

### Lambda Timeout
```bash
# Check execution time
aws logs filter-log-events \
  --log-group-name /aws/lambda/PutMetricLambdaFunction \
  --filter-pattern "Duration"
```

### DynamoDB Throttling
```bash
# Check for throttling
aws cloudwatch get-metric-statistics \
  --namespace AWS/DynamoDB \
  --metric-name UserErrors \
  --dimensions Name=TableName,Value=RoutesDDBTableIn \
  --start-time $(date -u -d '1 hour ago' +%Y-%m-%dT%H:%M:%S) \
  --end-time $(date -u +%Y-%m-%dT%H:%M:%S) \
  --period 300 \
  --statistics Sum
```

### Missing Metrics
```bash
# Check Lambda logs
aws logs tail /aws/lambda/PutMetricLambdaFunction --follow
```

---

## Cost Monitoring

```bash
# Get DynamoDB costs
aws ce get-cost-and-usage \
  --time-period Start=$(date -d '1 month ago' +%Y-%m-%d),End=$(date +%Y-%m-%d) \
  --granularity MONTHLY \
  --metrics BlendedCost \
  --filter file://filter.json

# filter.json:
{
  "Dimensions": {
    "Key": "SERVICE",
    "Values": ["Amazon DynamoDB"]
  }
}
```

---

## Success Criteria

✅ **Production Ready When:**
- Init Lambda: <15 min execution
- Put Metric Lambda: <5 min execution
- No DynamoDB throttling
- All metrics published
- Cost <$200/month
- Zero Lambda errors for 24 hours

---

## Next Steps

1. Complete this implementation
2. Load test with 5000+ routes
3. Monitor for 1 week
4. Implement Phase 2 optimizations (optional)
5. Document runbooks
6. Train operations team
