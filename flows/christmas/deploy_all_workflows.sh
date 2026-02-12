#!/bin/bash
# Deploy all 10 Christmas T-Shirt Scraper variants to Prefect

set -e  # Exit on error

echo "================================================================================"
echo "🚀 DEPLOYING 10 CHRISTMAS T-SHIRT SCRAPER WORKFLOWS TO PREFECT"
echo "================================================================================"

# Check Prefect is installed
if ! command -v prefect &> /dev/null; then
    echo "❌ Prefect not found! Install with: pip install prefect"
    exit 1
fi

# Check .env exists
if [ ! -f ".env" ]; then
    echo "❌ .env not found! Copy from .env.example"
    exit 1
fi

# Source env
export $(cat .env | xargs)

# Check APIFY_TOKEN
if [ -z "$APIFY_TOKEN" ]; then
    echo "❌ APIFY_TOKEN not set in .env!"
    exit 1
fi

echo "✅ Environment loaded"
echo "✅ APIFY_TOKEN: ${APIFY_TOKEN:0:20}..."
echo ""

# Variants to deploy
variants=(
    "01:mens_christmas:Mens Christmas"
    "02:womens_holiday:Womens Holiday"
    "03:funny_christmas:Funny Christmas"
    "04:ugly_sweater:Ugly Sweater"
    "05:santa_claus:Santa Claus"
    "06:kids_christmas:Kids Christmas"
    "07:couples_christmas:Couples Christmas"
    "08:graphic_tees:Graphic Tees"
    "09:holiday_polo:Holiday Polo"
    "10:long_sleeve:Long Sleeve"
)

deployed=0
failed=0

for variant in "${variants[@]}"; do
    IFS=':' read -r num name title <<< "$variant"
    
    echo "--------------------------------------------------------------------------------"
    echo "[$((deployed + failed + 1))/10] Deploying: $title"
    echo "--------------------------------------------------------------------------------"
    
    file="complete_variant_${num}_${name}.py"
    
    if [ ! -f "$file" ]; then
        echo "❌ File not found: $file"
        ((failed++))
        continue
    fi
    
    # Build deployment
    echo "📦 Building deployment..."
    if prefect deployment build "$file:${name}_scraper_continuous" \
        --name "$title Scraper (24/7)" \
        --tag "christmas" \
        --tag "t-shirt" \
        --tag "continuous" \
        --tag "$name" \
        --pool "default-agent-pool" \
        --output "${name}_deployment.yaml" \
        --skip-upload; then
        
        echo "✅ Build successful"
        
        # Apply deployment
        echo "🚀 Applying deployment..."
        if prefect deployment apply "${name}_deployment.yaml"; then
            echo "✅ Deployed: $title"
            ((deployed++))
        else
            echo "❌ Apply failed: $title"
            ((failed++))
        fi
    else
        echo "❌ Build failed: $title"
        ((failed++))
    fi
    
    echo ""
done

echo "================================================================================"
echo "📊 DEPLOYMENT SUMMARY"
echo "================================================================================"
echo "✅ Deployed: $deployed/10"
echo "❌ Failed: $failed/10"
echo ""

if [ $deployed -eq 10 ]; then
    echo "🎉 ALL 10 WORKFLOWS DEPLOYED SUCCESSFULLY!"
    echo ""
    echo "🚀 Next steps:"
    echo "  1. Start Prefect agent: prefect agent start -q default"
    echo "  2. Run workflows: prefect deployment run '<name>'"
    echo "  3. Monitor: http://localhost:4200"
    echo ""
    echo "🎯 Goal: 1000+ products → Run 2-5 workflows for 24 hours"
elif [ $deployed -gt 0 ]; then
    echo "⚠️  PARTIAL SUCCESS: $deployed workflows deployed"
    echo ""
    echo "Review errors above and retry failed deployments."
else
    echo "❌ ALL DEPLOYMENTS FAILED!"
    echo ""
    echo "Common issues:"
    echo "  - Prefect not running: prefect server start"
    echo "  - Wrong working directory"
    echo "  - Syntax errors in workflow files"
fi

echo "================================================================================"
