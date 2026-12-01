param(
    [string]$TableName = "ResumeDataTable-prod",
    [string]$Region = "us-east-1"
)

Write-Host "Creating DynamoDB table '$TableName' in $Region..."
aws dynamodb create-table `
    --table-name $TableName `
    --attribute-definitions AttributeName=pk,AttributeType=S AttributeName=sk,AttributeType=S `
    --key-schema AttributeName=pk,KeyType=HASH AttributeName=sk,KeyType=RANGE `
    --billing-mode PAY_PER_REQUEST `
    --region $Region

Write-Host "Waiting for table '$TableName' to become ACTIVE..."
aws dynamodb wait table-exists --table-name $TableName --region $Region

Write-Host "Seeding table from data/resume.json..."
$env:PYTHONPATH = "src"
python scripts/seed_dynamodb.py --table-name $TableName --region $Region
