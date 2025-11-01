# EDDN Migration Guide: Python 2.7 to Python 3.13

## 📋 Executive Summary

This comprehensive migration guide provides step-by-step instructions for upgrading the Elite Dangerous Data Network (EDDN) from the legacy Python 2.7 implementation to the modern Python 3.13+ architecture.

**Migration Type**: Complete architectural rewrite  
**Compatibility**: Not backward compatible  
**Estimated Downtime**: 2-4 hours (with proper planning)  
**Risk Level**: Medium (with mitigation strategies)  

---

## 🚨 Pre-Migration Requirements

### System Requirements

| Component | Minimum | Recommended |
|-----------|---------|-------------|
| **Python Version** | 3.13.0 | 3.13+ (latest) |
| **RAM** | 4GB | 8GB+ |
| **CPU** | 2 cores | 4+ cores |
| **Disk Space** | 10GB | 20GB+ |
| **OS** | Ubuntu 20.04+ | Ubuntu 22.04+ |

### Software Dependencies

```bash
# Required software stack
Python 3.13+
Docker 20.10+
Docker Compose 2.0+
MySQL 8.0+
Redis 7.0+ (optional)
Git 2.30+
```

### Pre-Migration Checklist

- [ ] **System Backup Complete**
- [ ] **Database Backup Created**
- [ ] **Configuration Documented**
- [ ] **Rollback Plan Prepared**
- [ ] **Team Notification Sent**
- [ ] **Maintenance Window Scheduled**

---

## 💾 Backup and Preparation

### 1. Complete System Backup

```bash
#!/bin/bash
# backup-eddn-system.sh

# Create backup directory
BACKUP_DIR="/opt/eddn/backup/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

# Backup database
mysqldump --single-transaction --routines --triggers \
  --user=eddn --password \
  eddn > "$BACKUP_DIR/eddn_database.sql"

# Backup configuration files
cp -r /opt/eddn/config/ "$BACKUP_DIR/config/"
cp -r /opt/eddn/systemd/ "$BACKUP_DIR/systemd/"

# Backup application code
tar -czf "$BACKUP_DIR/eddn_application.tar.gz" /opt/eddn/EDDN/

# Backup logs
cp -r /var/log/eddn/ "$BACKUP_DIR/logs/"

echo "Backup completed in: $BACKUP_DIR"
```

### 2. Document Current Configuration

```bash
# Export current configuration
python -c "
import json
with open('/opt/eddn/config/config.json', 'r') as f:
    config = json.load(f)
    
# Document all settings
print('Current EDDN Configuration:')
for key, value in config.items():
    print(f'{key}: {value}')
" > current_config_backup.txt
```

### 3. Test Environment Setup

```bash
# Clone production environment for testing
git clone /opt/eddn/EDDN /opt/eddn/EDDN_test
cd /opt/eddn/EDDN_test
git checkout code-analysis-and-optimization

# Test the migration process in isolation
docker-compose up -d --build
```

---

## 🔄 Step-by-Step Migration Process

### Phase 1: Environment Preparation

#### Step 1: Install Python 3.13

```bash
# Ubuntu/Debian
sudo apt update
sudo apt install software-properties-common
sudo add-apt-repository ppa:deadsnakes/ppa
sudo apt update
sudo apt install python3.13 python3.13-venv python3.13-dev

# Verify installation
python3.13 --version
# Expected: Python 3.13.x
```

#### Step 2: Install Docker and Docker Compose

```bash
# Install Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER

# Install Docker Compose
sudo curl -L "https://github.com/docker/compose/releases/download/v2.21.0/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
sudo chmod +x /usr/local/bin/docker-compose

# Verify installation
docker --version
docker-compose --version
```

#### Step 3: Prepare Application Directory

```bash
# Create new application directory
sudo mkdir -p /opt/eddn/modern
sudo chown $USER:$USER /opt/eddn/modern
cd /opt/eddn/modern

# Clone modern implementation
git clone https://github.com/EDToolbox/EDDN.git .
git checkout code-analysis-and-optimization
```

### Phase 2: Configuration Migration

#### Step 4: Convert Configuration Files

```bash
#!/bin/bash
# migrate-config.sh

# Read legacy config.json
LEGACY_CONFIG="/opt/eddn/config/config.json"
NEW_ENV_FILE="/opt/eddn/modern/.env"

# Convert JSON config to environment variables
python3.13 << EOF
import json
import os

# Read legacy configuration
with open('$LEGACY_CONFIG', 'r') as f:
    config = json.load(f)

# Convert to environment variables
env_vars = []

# Map legacy settings to new format
mapping = {
    'GATEWAY_HTTP_PORT': 'EDDN_GATEWAY__HTTP_PORT',
    'RELAY_HTTP_PORT': 'EDDN_RELAY__HTTP_PORT',
    'RELAY_DUPLICATE_MAX_MINUTES': 'EDDN_RELAY__DUPLICATE_MAX_MINUTES',
    'DATABASE_HOST': 'EDDN_DATABASE__HOST',
    'DATABASE_USER': 'EDDN_DATABASE__USER',
    'DATABASE_PASSWORD': 'EDDN_DATABASE__PASSWORD',
    'DATABASE_NAME': 'EDDN_DATABASE__NAME'
}

for old_key, new_key in mapping.items():
    if old_key in config:
        env_vars.append(f'{new_key}={config[old_key]}')

# Add new modern settings
env_vars.extend([
    'EDDN_ENVIRONMENT=production',
    'EDDN_DEBUG=false',
    'EDDN_SECURITY__ENABLE_RATE_LIMITING=true',
    'EDDN_SECURITY__RATE_LIMIT_REQUESTS=100'
])

# Write to .env file
with open('$NEW_ENV_FILE', 'w') as f:
    f.write('\n'.join(env_vars))

print(f'Configuration migrated to {NEW_ENV_FILE}')
EOF
```

#### Step 5: Database Schema Compatibility Check

```bash
# Verify database schema compatibility
python3.13 << EOF
import mysql.connector
import sys

try:
    # Connect to database using legacy credentials
    conn = mysql.connector.connect(
        host='localhost',
        user='eddn',
        password='your_password',
        database='eddn'
    )
    
    cursor = conn.cursor()
    
    # Check required tables exist
    required_tables = ['messages', 'relay_stats', 'gateway_stats']
    cursor.execute("SHOW TABLES")
    existing_tables = [table[0] for table in cursor.fetchall()]
    
    missing_tables = set(required_tables) - set(existing_tables)
    if missing_tables:
        print(f'Missing tables: {missing_tables}')
        sys.exit(1)
    
    print('Database schema compatibility check: PASSED')
    
except Exception as e:
    print(f'Database check failed: {e}')
    sys.exit(1)
finally:
    if 'conn' in locals():
        conn.close()
EOF
```

### Phase 3: Service Migration

#### Step 6: Stop Legacy Services

```bash
# Stop all legacy EDDN services
sudo systemctl stop eddn@gateway
sudo systemctl stop eddn@relay
sudo systemctl stop eddn@monitor
sudo systemctl stop eddn@bouncer

# Verify services are stopped
sudo systemctl status eddn@gateway
sudo systemctl status eddn@relay
```

#### Step 7: Deploy Modern Services

```bash
# Navigate to modern application directory
cd /opt/eddn/modern

# Build and start modern services
docker-compose up -d --build

# Wait for services to be ready
echo "Waiting for services to start..."
sleep 30

# Verify services are running
docker-compose ps
docker-compose logs gateway
docker-compose logs relay
```

#### Step 8: Health Check Validation

```bash
#!/bin/bash
# health-check.sh

# Check gateway health
GATEWAY_HEALTH=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8081/health/)
if [ "$GATEWAY_HEALTH" != "200" ]; then
    echo "Gateway health check failed: $GATEWAY_HEALTH"
    exit 1
fi

# Check relay health
RELAY_HEALTH=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:9090/health/)
if [ "$RELAY_HEALTH" != "200" ]; then
    echo "Relay health check failed: $RELAY_HEALTH"
    exit 1
fi

# Test message upload
TEST_MESSAGE='{"test": "migration_validation", "timestamp": "'$(date -u +%Y-%m-%dT%H:%M:%SZ)'"}'
UPLOAD_RESPONSE=$(curl -s -X POST \
    -H "Content-Type: application/json" \
    -d "$TEST_MESSAGE" \
    http://localhost:8081/upload/)

if [[ "$UPLOAD_RESPONSE" == *"status"* ]]; then
    echo "Message upload test: PASSED"
else
    echo "Message upload test: FAILED"
    echo "Response: $UPLOAD_RESPONSE"
    exit 1
fi

echo "All health checks: PASSED"
```

### Phase 4: Configuration Verification

#### Step 9: Performance Baseline

```bash
# Run performance tests
ab -n 1000 -c 10 http://localhost:8081/health/

# Monitor resource usage
docker stats --no-stream

# Check error logs
docker-compose logs --tail=50 gateway
docker-compose logs --tail=50 relay
```

#### Step 10: Integration Testing

```bash
#!/bin/bash
# integration-test.sh

# Test various message types
TEST_MESSAGES=(
    '{"event": "commodity", "timestamp": "'$(date -u +%Y-%m-%dT%H:%M:%SZ)'", "data": {"test": true}}'
    '{"event": "outfitting", "timestamp": "'$(date -u +%Y-%m-%dT%H:%M:%SZ)'", "data": {"test": true}}'
    '{"event": "shipyard", "timestamp": "'$(date -u +%Y-%m-%dT%H:%M:%SZ)'", "data": {"test": true}}'
)

for message in "${TEST_MESSAGES[@]}"; do
    echo "Testing message: $message"
    response=$(curl -s -X POST \
        -H "Content-Type: application/json" \
        -d "$message" \
        http://localhost:8081/upload/)
    
    if [[ "$response" == *"error"* ]]; then
        echo "Integration test failed for message: $message"
        echo "Response: $response"
        exit 1
    fi
done

echo "Integration tests: PASSED"
```

---

## 🔄 Rollback Procedures

### Emergency Rollback (If Issues Occur)

```bash
#!/bin/bash
# emergency-rollback.sh

echo "Starting emergency rollback..."

# Stop modern services
cd /opt/eddn/modern
docker-compose down

# Restore database if needed
mysql -u eddn -p eddn < /opt/eddn/backup/latest/eddn_database.sql

# Restore legacy configuration
sudo cp -r /opt/eddn/backup/latest/config/ /opt/eddn/
sudo cp -r /opt/eddn/backup/latest/systemd/ /opt/eddn/

# Start legacy services
sudo systemctl start eddn@gateway
sudo systemctl start eddn@relay
sudo systemctl start eddn@monitor

# Verify legacy services
sleep 10
curl http://localhost:8081/upload/

echo "Emergency rollback completed"
```

### Planned Rollback (Testing Complete)

```bash
#!/bin/bash
# planned-rollback.sh

# Gracefully stop modern services
cd /opt/eddn/modern
docker-compose down --timeout 30

# Start legacy services
sudo systemctl start eddn@gateway
sudo systemctl start eddn@relay

echo "Planned rollback to legacy system completed"
```

---

## 📊 Post-Migration Validation

### Performance Validation

```bash
#!/bin/bash
# performance-validation.sh

# Run comprehensive performance tests
echo "Running performance validation..."

# Throughput test
ab -n 10000 -c 100 http://localhost:8081/upload/ > performance_results.txt

# Memory usage check
docker stats --no-stream | grep eddn > memory_usage.txt

# Response time validation
for i in {1..100}; do
    start_time=$(date +%s%N)
    curl -s http://localhost:8081/health/ > /dev/null
    end_time=$(date +%s%N)
    duration=$((($end_time - $start_time) / 1000000))
    echo "$duration ms" >> response_times.txt
done

# Calculate average response time
avg_response=$(awk '{sum+=$1} END {print sum/NR}' response_times.txt)
echo "Average response time: $avg_response ms"

# Validate performance targets
if (( $(echo "$avg_response < 50" | bc -l) )); then
    echo "Performance validation: PASSED"
else
    echo "Performance validation: FAILED (target: <50ms, actual: ${avg_response}ms)"
fi
```

### Data Integrity Validation

```bash
#!/bin/bash
# data-integrity-check.sh

# Count messages before and after migration
MESSAGES_BEFORE=$(mysql -u eddn -p -se "SELECT COUNT(*) FROM eddn.messages WHERE timestamp >= DATE_SUB(NOW(), INTERVAL 24 HOUR)")
echo "Messages in last 24h before migration: $MESSAGES_BEFORE"

# Send test messages and verify they're processed
for i in {1..10}; do
    curl -s -X POST \
        -H "Content-Type: application/json" \
        -d '{"test_id": '$i', "timestamp": "'$(date -u +%Y-%m-%dT%H:%M:%SZ)'"}' \
        http://localhost:8081/upload/
done

sleep 5

# Count new messages
MESSAGES_AFTER=$(mysql -u eddn -p -se "SELECT COUNT(*) FROM eddn.messages WHERE timestamp >= DATE_SUB(NOW(), INTERVAL 1 MINUTE)")
echo "New messages processed: $MESSAGES_AFTER"

if [ "$MESSAGES_AFTER" -ge 10 ]; then
    echo "Data integrity validation: PASSED"
else
    echo "Data integrity validation: FAILED"
fi
```

---

## 🛡️ Security Validation

### Security Checklist Post-Migration

```bash
#!/bin/bash
# security-validation.sh

# Check for open ports
echo "Checking open ports..."
netstat -tuln | grep -E "(8081|9090|3306|6379)"

# Validate SSL/TLS configuration
if command -v openssl &> /dev/null; then
    echo "Testing SSL configuration..."
    openssl s_client -connect localhost:8081 -verify_return_error < /dev/null
fi

# Check Docker security
echo "Validating Docker security..."
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
    aquasec/trivy image eddn_gateway:latest

# Validate firewall rules
sudo ufw status verbose

echo "Security validation completed"
```

---

## 📈 Monitoring Setup

### Configure Production Monitoring

```bash
# Setup Prometheus monitoring
cd /opt/eddn/modern

# Create monitoring configuration
cat > monitoring/prometheus.yml << EOF
global:
  scrape_interval: 15s

scrape_configs:
  - job_name: 'eddn-gateway'
    static_configs:
      - targets: ['localhost:8081']
    metrics_path: '/metrics'
  
  - job_name: 'eddn-relay'
    static_configs:
      - targets: ['localhost:9090']
    metrics_path: '/metrics'
EOF

# Start monitoring stack
docker-compose -f docker-compose.monitoring.yml up -d

# Access Grafana dashboard
echo "Grafana available at: http://localhost:3000 (admin/admin)"
```

### Setup Alerting

```yaml
# alertmanager.yml
global:
  smtp_smarthost: 'localhost:587'
  smtp_from: 'alerts@eddn.io'

route:
  group_by: ['alertname']
  group_wait: 10s
  group_interval: 10s
  repeat_interval: 1h
  receiver: 'web.hook'

receivers:
- name: 'web.hook'
  email_configs:
  - to: 'admin@eddn.io'
    subject: 'EDDN Alert: {{ .GroupLabels.alertname }}'
    body: |
      {{ range .Alerts }}
      Alert: {{ .Annotations.summary }}
      Description: {{ .Annotations.description }}
      {{ end }}
```

---

## 📋 Final Migration Checklist

### Pre-Go-Live Validation

- [ ] **All services healthy** (HTTP 200 responses)
- [ ] **Database connectivity confirmed**
- [ ] **Message processing functional**
- [ ] **Performance targets met**
- [ ] **Security scans passed**
- [ ] **Monitoring configured**
- [ ] **Alerting tested**
- [ ] **Rollback plan validated**
- [ ] **Team trained on new system**
- [ ] **Documentation updated**

### Go-Live Activities

1. **Final backup** of legacy system
2. **DNS/Load balancer** cutover (if applicable)
3. **Service announcement** to users
4. **Monitor system** for first 24 hours
5. **Legacy system** kept on standby for 48 hours

### Post-Migration Tasks

- [ ] **Performance monitoring** (first week)
- [ ] **User feedback** collection
- [ ] **Legacy system decommission** (after 1 month)
- [ ] **Documentation updates**
- [ ] **Team training completion**
- [ ] **Lessons learned** documentation

---

## 🚨 Troubleshooting Guide

### Common Issues and Solutions

#### Issue: Service Won't Start

```bash
# Check Docker logs
docker-compose logs gateway
docker-compose logs relay

# Common solutions:
# 1. Port conflicts
sudo netstat -tuln | grep 8081
sudo lsof -i :8081

# 2. Configuration errors
docker-compose config

# 3. Resource constraints
docker system df
docker system prune -a
```

#### Issue: Database Connection Failures

```bash
# Test database connectivity
docker-compose exec gateway python -c "
import asyncio
import aiomysql

async def test_db():
    try:
        conn = await aiomysql.connect(
            host='localhost',
            user='eddn',
            password='your_password',
            db='eddn'
        )
        print('Database connection: SUCCESS')
        conn.close()
    except Exception as e:
        print(f'Database connection: FAILED - {e}')

asyncio.run(test_db())
"
```

#### Issue: Performance Degradation

```bash
# Monitor resource usage
docker stats

# Check for memory leaks
docker-compose exec gateway python -c "
import psutil
import os
process = psutil.Process(os.getpid())
print(f'Memory usage: {process.memory_info().rss / 1024 / 1024:.2f} MB')
"

# Restart services if needed
docker-compose restart gateway relay
```

---

## 📞 Support and Contact Information

### Emergency Contacts

- **Primary**: EDCD Dev Team - dev@edcd.io
- **Secondary**: System Administrator - admin@edcd.io
- **Emergency**: On-call engineer - +1-555-EDCD-911

### Documentation Resources

- **API Documentation**: http://localhost:8081/docs
- **Monitoring Dashboard**: http://localhost:3000
- **Project Repository**: https://github.com/EDToolbox/EDDN
- **Issue Tracker**: https://github.com/EDToolbox/EDDN/issues

### Community Support

- **Discord**: #edcd-development
- **Forum**: https://forums.frontier.co.uk/forums/elite-dangerous-data-network/
- **Reddit**: r/EliteDangerous

---

**Migration Guide Version**: 1.0  
**Last Updated**: November 1, 2025  
**Next Review**: February 1, 2026