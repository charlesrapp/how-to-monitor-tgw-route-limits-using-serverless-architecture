# This script pushes the metric of routes in and out, from and to all attachments of a transit gateway. It also pushes metric for total routes in a transit gateway.

import json
import boto3
import os

# Initialized boto3 clients used in this function
tgwregion = os.environ['tgwregion']
aws_region = os.environ.get('AWS_REGION', 'us-west-2')
dynamodb = boto3.client('dynamodb', region_name=aws_region)
ec2 = boto3.client('ec2', region_name=tgwregion)
cloudwatch = boto3.client('cloudwatch', region_name=aws_region)
ddbtableout= os.environ['ddbtableout']
ddbtablein= os.environ['ddbtablein']
namespace = os.environ['NameSpace']


def lambda_handler(event, context):
    try:
        response = ec2.describe_transit_gateway_attachments()
        
        # Track unique TGWs for total count
        tgw_totals = {}
        
        # Iterate through attachments and calculate route counts
        for attachment in response['TransitGatewayAttachments']:
            TransitGatewayAttachmentId = attachment['TransitGatewayAttachmentId']
            TransitGatewayRouteTableId = attachment['Association']['TransitGatewayRouteTableId']
            ResourceType = attachment['ResourceType']
            ResourceId = attachment['ResourceId']
            DimensionName = ResourceType+"-"+ResourceId
            DimensionNameIn = DimensionName+"-IN"
            DimensionNameOut = DimensionName+"-Out"
            TransitGatewayId = attachment['TransitGatewayId']
            TGWTotal = TransitGatewayId+"-Total"
            
            # Query routes advertised by the attachment to TGW using GSI
            try:
                In = dynamodb.query(
                    TableName=ddbtablein,
                    IndexName='tgwAttachmentId-index',
                    KeyConditionExpression='tgwAttachmentId = :id',
                    ExpressionAttributeValues={':id': {'S': TransitGatewayAttachmentId}},
                    Select='COUNT'
                )
                count_in = In['Count']
            except Exception as e:
                print(f"Error querying routes for attachment {TransitGatewayAttachmentId}: {str(e)}")
                count_in = 0
            
            # Push incoming route counts to CloudWatch
            putMetricIn = cloudwatch.put_metric_data(
                MetricData=[
                    {
                        'MetricName': 'Routes',
                        'Dimensions': [
                            {
                                'Name': DimensionName,
                                'Value': DimensionNameIn
                            },
                        ],
                        'Unit': 'Count',
                        'Value': count_in
                    },
                ],
                Namespace=namespace
            )
            
            # Query routes propagated to the attachment by TGW
            # Note: This still requires filtering, but on a smaller dataset (routes in specific route table)
            try:
                Out = dynamodb.query(
                    TableName=ddbtableout,
                    KeyConditionExpression='transitGatewayRouteTableId = :rtid',
                    FilterExpression='tgwAttachmentId <> :aid AND routeState = :state',
                    ExpressionAttributeValues={
                        ':rtid': {'S': TransitGatewayRouteTableId},
                        ':aid': {'S': TransitGatewayAttachmentId},
                        ':state': {'S': 'active'}
                    },
                    Select='COUNT'
                )
                count_out = Out['Count']
            except Exception as e:
                print(f"Error querying outgoing routes for attachment {TransitGatewayAttachmentId}: {str(e)}")
                count_out = 0
            
            # Push outgoing route counts to CloudWatch
            putMetricOut = cloudwatch.put_metric_data(
                MetricData = [
                    {
                        'MetricName': 'Routes',
                        'Dimensions': [
                            {
                                'Name': DimensionName,
                                'Value': DimensionNameOut
                        },
                     ],
                        'Unit': 'Count',
                        'Value': count_out
                },
                ],
                Namespace = namespace
            )
            
            # Track TGW for total count
            if TransitGatewayId not in tgw_totals:
                tgw_totals[TransitGatewayId] = TGWTotal
        
        # Query total routes for each TGW using GSI
        for TransitGatewayId, TGWTotal in tgw_totals.items():
            try:
                Total = dynamodb.query(
                    TableName=ddbtableout,
                    IndexName='transitGatewayId-index',
                    KeyConditionExpression='transitGatewayId = :id',
                    ExpressionAttributeValues={':id': {'S': TransitGatewayId}},
                    Select='COUNT'
                )
                total_count = Total['Count']
            except Exception as e:
                print(f"Error querying total routes for TGW {TransitGatewayId}: {str(e)}")
                total_count = 0
            
            # Push total route counts to CloudWatch
            putMetricTotal = cloudwatch.put_metric_data(
                MetricData=[
                {
                    'MetricName': 'Routes',
                    'Dimensions': [
                        {
                            'Name': TGWTotal,
                            'Value': 'Total'
                        },
                    ],
                        'Unit': 'Count',
                        'Value': total_count
                    },
                    ],
                    Namespace = namespace
                )
        
        return {
            'statusCode': 200,
            'body': json.dumps(f'Successfully published metrics for {len(response["TransitGatewayAttachments"])} attachments')
        }
        
    except Exception as e:
        print(f"Fatal error in lambda_handler: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps(f'Error: {str(e)}')
        }
