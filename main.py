import yaml
import argparse
import csv
import os
from datetime import datetime
from typing import List, Dict, Tuple, Set
from copy import deepcopy

import settings
import utils.log_handler as logger
log = logger.log
from utils.auth_handler import Auth
import utils.input_utils as input
import utils.data_utils as data_utils
import utils.general_utils as utils
from utils.log_handler import IterationMetrics
import api
from api.exceptions import PTWrapperLibraryFailed


class TagDeletionConfig:
    """Configuration class for tag deletion operations"""
    def __init__(self):
        self.csv_file = ""
        self.object_types = []
        self.ignore_tenant_cleanup = False
        self.dry_run = False
        self.tags_to_delete = []
        self.instance_url = None
        self.username = None
        self.password = None
        

class ObjectLoadResults:
    """Results from loading objects with error tracking"""
    def __init__(self):
        self.clients = []
        self.assets = []
        self.reports = []
        self.findings = []
        self.writeups = []
        self.ctem_instances = []  # Future placeholder
        
        self.load_errors = {
            "clients": False,
            "assets": False,
            "reports": False,
            "findings": False,
            "writeups": False,
            "ctem_instances": False
        }


class OperationResults:
    """Track results of tag deletion operations"""
    def __init__(self):
        self.successful_deletions = {
            "clients": [],
            "assets": [],
            "reports": [],
            "findings": [],
            "writeups": [],
            "ctem_instances": []
        }
        
        self.failed_deletions = {
            "clients": [],
            "assets": [],
            "reports": [],
            "findings": [],
            "writeups": [],
            "ctem_instances": []
        }
        
        self.tenant_tags_removed = []
        self.tenant_tags_failed = []
        
        self.skipped_objects = {
            "clients": 0,
            "assets": 0,
            "reports": 0,
            "findings": 0,
            "writeups": 0,
            "ctem_instances": 0
        }


def parse_cli_arguments():
    """Parse command line arguments for the tag deletion script"""
    parser = argparse.ArgumentParser(
        description='Bulk delete tags from Plextrac objects using CSV input',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py --csv-file tags.csv --objects all
  python main.py --csv-file tags.csv --objects clients,assets --ignore-tenant-cleanup
  python main.py --csv-file tags.csv --objects all --dry-run
        """
    )
    
    parser.add_argument(
        '--csv-file',
        required=True,
        help='Path to CSV file containing tags to delete (single column, no headers)'
    )
    
    parser.add_argument(
        '--objects',
        required=True,
        help='Object types to process tags on. Use "all" for all supported types, or comma-separated list (clients,assets,reports,findings,writeups)'
    )
    
    parser.add_argument(
        '--ignore-tenant-cleanup',
        action='store_true',
        help='Skip tenant-level tag cleanup for faster execution'
    )
    
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Preview what would be deleted without making changes'
    )
    
    # Authentication arguments (CLI takes precedence over config.yaml)
    parser.add_argument(
        '--instance-url',
        help='Plextrac instance URL (e.g., https://yourapp.plextrac.com). CLI arg takes precedence over config.yaml'
    )
    
    parser.add_argument(
        '--username',
        help='Username for authentication. CLI arg takes precedence over config.yaml'
    )
    
    parser.add_argument(
        '--password',
        help='Password for authentication. CLI arg takes precedence over config.yaml'
    )
    
    args = parser.parse_args()
    
    return args


def load_and_merge_config(cli_args, config_yaml: dict) -> TagDeletionConfig:
    """Load and merge CLI args with config.yaml. CLI args take precedence."""
    config = TagDeletionConfig()
    
    config.csv_file = cli_args.csv_file
    config.ignore_tenant_cleanup = cli_args.ignore_tenant_cleanup
    config.dry_run = cli_args.dry_run
    
    # Parse object types
    if cli_args.objects == 'all':
        config.object_types = ['clients', 'assets', 'reports', 'findings', 'writeups', 'ctem_instances']
    else:
        valid_object_types = ['clients', 'assets', 'reports', 'findings', 'writeups', 'ctem_instances']
        config.object_types = [obj.strip() for obj in cli_args.objects.split(',') if obj.strip()]
        
        invalid_types = [obj for obj in config.object_types if obj not in valid_object_types]
        if invalid_types:
            log.critical(f'Invalid object types: {", ".join(invalid_types)}')
            log.critical(f'Valid object types: {", ".join(valid_object_types)}')
            exit()

    if not config.object_types:
        log.critical('No valid object types specified')
        exit()
    
    # Merge authentication settings - CLI args take precedence over config.yaml
    config.instance_url = cli_args.instance_url if cli_args.instance_url else config_yaml.get('instance_url', '')
    config.username = cli_args.username if cli_args.username else config_yaml.get('username', '')
    config.password = cli_args.password if cli_args.password else config_yaml.get('password', '')
    
    return config


def load_tags_from_csv(csv_file_path: str) -> List[str]:
    """Load tags from CSV file using existing utility"""
    try:
        # Use existing CSV loading utility
        csv_data = input.load_csv_data("Enter path to CSV file with tags to delete", csv_file_path)
        
        # Extract tags from first column (all rows, no header)
        tags = []
        for row in csv_data.csv:
            if row and len(row) > 0:
                tag = str(row[0]).strip()
                if tag:
                    tags.append(tag)
        
        if not tags:
            log.critical('No valid tags found in CSV file')
            exit()
        
        log.info(f'Loaded {len(tags)} tags from CSV file: {csv_data.file_path}')
        return tags
        
    except Exception as e:
        log.critical(f'Error loading CSV file: {e}')
        exit()


def load_objects_for_deletion(selected_object_types: List[str], auth: Auth) -> ObjectLoadResults:
    """Load all objects for tag deletion using improved data_utils functions"""
    log.info('Loading objects from Plextrac instance...')
    results = ObjectLoadResults()
    
    # Load clients if needed
    if 'clients' in selected_object_types:
        log.info('Loading clients...')
        success = data_utils.get_page_of_clients(auth=auth, clients=results.clients)
        results.load_errors['clients'] = not success
        if success:
            log.info(f'Loaded {len(results.clients)} clients')
        else:
            log.error('Failed to load clients')
    
    # Load assets if needed
    if 'assets' in selected_object_types:
        log.info('Loading assets...')
        success = data_utils.get_page_of_assets(auth=auth, assets=results.assets)
        results.load_errors['assets'] = not success
        if success:
            log.info(f'Loaded {len(results.assets)} assets')
        else:
            log.error('Failed to load assets')
    
    # Load reports if needed (also needed for findings)
    if 'reports' in selected_object_types or 'findings' in selected_object_types:
        log.info('Loading reports...')
        success = data_utils.get_page_of_reports(page=0, auth=auth, reports=results.reports)
        results.load_errors['reports'] = not success
        if success:
            log.info(f'Loaded {len(results.reports)} reports')
        else:
            log.error('Failed to load reports')
    
    # Load findings if needed (loaded from reports)
    if 'findings' in selected_object_types and not results.load_errors['reports']:
        log.info('Loading findings from reports...')
        total_findings = 0
        for report in results.reports:
            if report.get('findings', 0) > 0:
                findings = []
                success = data_utils.get_page_of_report_findings(
                    report['client_id'], 
                    report['id'], 
                    page=0,
                    auth=auth, 
                    findings=findings
                )
                if success:
                    results.findings.extend(findings)
                    total_findings += len(findings)
                else:
                    results.load_errors['findings'] = True
                    log.warning(f'Failed to load findings from report {report["name"]}')
        
        if not results.load_errors['findings']:
            log.info(f'Loaded {total_findings} findings from reports')
        else:
            log.error('Some findings failed to load')
    
    # Load writeups if needed
    if 'writeups' in selected_object_types:
        log.info('Loading writeups...')
        success = data_utils.get_writeups(auth=auth, writeups=results.writeups)
        results.load_errors['writeups'] = not success
        if success:
            log.info(f'Loaded {len(results.writeups)} writeups')
        else:
            log.error('Failed to load writeups')
    
    # Load CTEM instances if needed
    if 'ctem_instances' in selected_object_types:
        log.info('Loading CTEM instances...')
        success = data_utils.get_page_of_instances(auth=auth, instances=results.ctem_instances)
        results.load_errors['ctem_instances'] = not success
        if success:
            log.info(f'Loaded {len(results.ctem_instances)} CTEM instances')
        else:
            log.error('Failed to load CTEM instances')
    
    return results


def object_needs_tag_deletion(obj_tags: List[str], tags_to_find: List[str]) -> bool:
    """Check if an object has tags that need to be deleted"""
    if not obj_tags or not tags_to_find:
        return False
    return any(tag in tags_to_find for tag in obj_tags)


def remove_tags_from_object(obj_tags: List[str], tags_to_remove: List[str]) -> List[str]:
    """Remove specified tags from object's tag list"""
    return [tag for tag in obj_tags if tag not in tags_to_remove]


def process_tag_deletions(config: TagDeletionConfig, objects: ObjectLoadResults, auth: Auth) -> OperationResults:
    """Process tag deletions for all loaded objects"""
    log.info(f'Processing tag deletions for {len(config.tags_to_delete)} tags...')
    
    if config.dry_run:
        log.warning('DRY RUN MODE - No changes will be made')
    
    results = OperationResults()
    
    # Process clients
    if 'clients' in config.object_types and objects.clients:
        results = process_client_tag_deletions(config, objects.clients, results, auth)
    
    # Process assets
    if 'assets' in config.object_types and objects.assets:
        results = process_asset_tag_deletions(config, objects.assets, results, auth)
    
    # Process reports
    if 'reports' in config.object_types and objects.reports:
        results = process_report_tag_deletions(config, objects.reports, results, auth)
    
    # Process findings
    if 'findings' in config.object_types and objects.findings:
        results = process_finding_tag_deletions(config, objects.findings, results, auth)
    
    # Process writeups
    if 'writeups' in config.object_types and objects.writeups:
        results = process_writeup_tag_deletions(config, objects.writeups, results, auth)
    
    # Process CTEM instances
    if 'ctem_instances' in config.object_types and objects.ctem_instances:
        results = process_instance_tag_deletions(config, objects.ctem_instances, results, auth)
    
    return results


def process_client_tag_deletions(config: TagDeletionConfig, clients: List[Dict], results: OperationResults, auth: Auth) -> OperationResults:
    """Process tag deletions for client objects"""
    metrics = IterationMetrics(len(clients))
    log.info(f'Processing {len(clients)} clients...')
    
    for client in clients:
        try:
            if not object_needs_tag_deletion(client.get('tags', []), config.tags_to_delete):
                log.debug(f'Client {client["name"]} has no tags to delete')
                log.info(metrics.print_iter_metrics())
                continue
            
            original_tags = client.get('tags', []).copy()
            new_tags = remove_tags_from_object(original_tags, config.tags_to_delete)
            
            if config.dry_run:
                log.info(f'[DRY RUN] Would delete tags from client {client["name"]}: {[tag for tag in original_tags if tag in config.tags_to_delete]}')
                results.successful_deletions['clients'].append({
                    'object_id': client['client_id'],
                    'name': client['name'],
                    'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                })
            else:
                # Update client
                client_update_payload = {"tags": new_tags}
                response = api.clients.update_client(auth.base_url, auth.get_auth_headers(), client['client_id'], client_update_payload)
                
                if response.json.get('status') == 'success':
                    results.successful_deletions['clients'].append({
                        'object_id': client['client_id'],
                        'name': client['name'],
                        'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                    })
                    log.success(f'Updated tags for client {client["name"]}')
                else:
                    raise Exception(f'API returned non-success status: {response.json}')
        
        except Exception as e:
            log.exception(f'Failed to process client {client.get("name", "unknown")}: {e}')
            results.failed_deletions['clients'].append({
                'object_id': client.get('client_id'),
                'name': client.get('name', 'unknown'),
                'error': str(e),
                'tags_attempted': client.get('tags', [])
            })
            results.skipped_objects['clients'] += 1
        
        log.info(metrics.print_iter_metrics())
    
    return results


def process_asset_tag_deletions(config: TagDeletionConfig, assets: List[Dict], results: OperationResults, auth: Auth) -> OperationResults:
    """Process tag deletions for asset objects"""
    metrics = IterationMetrics(len(assets))
    log.info(f'Processing {len(assets)} assets...')
    
    for asset in assets:
        try:
            if not object_needs_tag_deletion(asset.get('tags', []), config.tags_to_delete):
                log.debug(f'Asset {asset["asset"]} has no tags to delete')
                log.info(metrics.print_iter_metrics())
                continue
            
            original_tags = asset.get('tags', []).copy()
            new_tags = remove_tags_from_object(original_tags, config.tags_to_delete)
            
            if config.dry_run:
                log.info(f'[DRY RUN] Would delete tags from asset {asset["asset"]}: {[tag for tag in original_tags if tag in config.tags_to_delete]}')
                results.successful_deletions['assets'].append({
                    'object_id': asset['id'],
                    'name': asset['asset'],
                    'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                })
            else:
                # Get full asset object for update
                response = api.assets.get_asset(auth.base_url, auth.get_auth_headers(), asset['clientId'], asset['id'])
                asset_update_payload = response.json
                
                # Update tags
                asset_update_payload['tags'] = new_tags
                
                # Update asset
                response = api.assets.update_asset(auth.base_url, auth.get_auth_headers(), asset['clientId'], asset['id'], asset_update_payload)
                
                if response.json.get('message') == 'success':
                    results.successful_deletions['assets'].append({
                        'object_id': asset['id'],
                        'name': asset['asset'],
                        'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                    })
                    log.success(f'Updated tags for asset {asset["asset"]}')
                else:
                    raise Exception(f'API returned non-success message: {response.json}')
        
        except Exception as e:
            log.exception(f'Failed to process asset {asset.get("asset", "unknown")}: {e}')
            results.failed_deletions['assets'].append({
                'object_id': asset.get('id'),
                'name': asset.get('asset', 'unknown'),
                'error': str(e),
                'tags_attempted': asset.get('tags', [])
            })
            results.skipped_objects['assets'] += 1
        
        log.info(metrics.print_iter_metrics())
    
    return results


def process_report_tag_deletions(config: TagDeletionConfig, reports: List[Dict], results: OperationResults, auth: Auth) -> OperationResults:
    """Process tag deletions for report objects"""
    metrics = IterationMetrics(len(reports))
    log.info(f'Processing {len(reports)} reports...')
    
    for report in reports:
        try:
            if not object_needs_tag_deletion(report.get('tags', []), config.tags_to_delete):
                log.debug(f'Report {report["name"]} has no tags to delete')
                log.info(metrics.print_iter_metrics())
                continue
            
            original_tags = report.get('tags', []).copy()
            new_tags = remove_tags_from_object(original_tags, config.tags_to_delete)
            
            if config.dry_run:
                log.info(f'[DRY RUN] Would delete tags from report {report["name"]}: {[tag for tag in original_tags if tag in config.tags_to_delete]}')
                results.successful_deletions['reports'].append({
                    'object_id': report['id'],
                    'name': report['name'],
                    'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                })
            else:
                # Update report
                report_update_payload = {"tags": new_tags}
                response = api.reports.update_report(auth.base_url, auth.get_auth_headers(), report['client_id'], report['id'], report_update_payload)
                
                if response.json.get('status') == 'success':
                    results.successful_deletions['reports'].append({
                        'object_id': report['id'],
                        'name': report['name'],
                        'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                    })
                    log.success(f'Updated tags for report {report["name"]}')
                else:
                    raise Exception(f'API returned non-success status: {response.json}')
        
        except Exception as e:
            log.exception(f'Failed to process report {report.get("name", "unknown")}: {e}')
            results.failed_deletions['reports'].append({
                'object_id': report.get('id'),
                'name': report.get('name', 'unknown'),
                'error': str(e),
                'tags_attempted': report.get('tags', [])
            })
            results.skipped_objects['reports'] += 1
        
        log.info(metrics.print_iter_metrics())
    
    return results


def process_finding_tag_deletions(config: TagDeletionConfig, findings: List[Dict], results: OperationResults, auth: Auth) -> OperationResults:
    """Process tag deletions for finding objects"""
    metrics = IterationMetrics(len(findings))
    log.info(f'Processing {len(findings)} findings...')
    
    for finding in findings:
        try:
            if not object_needs_tag_deletion(finding.get('tags', []), config.tags_to_delete):
                log.debug(f'Finding {finding["title"]} has no tags to delete')
                log.info(metrics.print_iter_metrics())
                continue
            
            original_tags = finding.get('tags', []).copy()
            new_tags = remove_tags_from_object(original_tags, config.tags_to_delete)
            
            if config.dry_run:
                log.info(f'[DRY RUN] Would delete tags from finding {finding["title"]}: {[tag for tag in original_tags if tag in config.tags_to_delete]}')
                results.successful_deletions['findings'].append({
                    'object_id': finding['flaw_id'],
                    'name': finding['title'],
                    'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                })
            else:
                # Get full finding object for update
                response = api.findings.get_finding(auth.base_url, auth.get_auth_headers(), finding['client_id'], finding['report_id'], finding['flaw_id'])
                finding_update_payload = response.json
                
                # Update tags
                finding_update_payload['tags'] = new_tags
                
                # Update finding
                response = api.findings.update_finding(auth.base_url, auth.get_auth_headers(), finding['client_id'], finding['report_id'], finding['flaw_id'], finding_update_payload)
                
                if response.json.get('message') == 'success':
                    results.successful_deletions['findings'].append({
                        'object_id': finding['flaw_id'],
                        'name': finding['title'],
                        'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                    })
                    log.success(f'Updated tags for finding {finding["title"]}')
                else:
                    raise Exception(f'API returned non-success message: {response.json}')
        
        except Exception as e:
            log.exception(f'Failed to process finding {finding.get("title", "unknown")}: {e}')
            results.failed_deletions['findings'].append({
                'object_id': finding.get('flaw_id'),
                'name': finding.get('title', 'unknown'),
                'error': str(e),
                'tags_attempted': finding.get('tags', [])
            })
            results.skipped_objects['findings'] += 1
        
        log.info(metrics.print_iter_metrics())
    
    return results


def process_writeup_tag_deletions(config: TagDeletionConfig, writeups: List[Dict], results: OperationResults, auth: Auth) -> OperationResults:
    """Process tag deletions for writeup objects"""
    metrics = IterationMetrics(len(writeups))
    log.info(f'Processing {len(writeups)} writeups...')
    
    for writeup in writeups:
        try:
            if not object_needs_tag_deletion(writeup.get('tags', []), config.tags_to_delete):
                log.debug(f'Writeup {writeup["title"]} has no tags to delete')
                log.info(metrics.print_iter_metrics())
                continue
            
            original_tags = writeup.get('tags', []).copy()
            new_tags = remove_tags_from_object(original_tags, config.tags_to_delete)
            
            if config.dry_run:
                log.info(f'[DRY RUN] Would delete tags from writeup {writeup["title"]}: {[tag for tag in original_tags if tag in config.tags_to_delete]}')
                results.successful_deletions['writeups'].append({
                    'object_id': writeup['doc_id'],
                    'name': writeup['title'],
                    'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                })
            else:
                # Create writeup payload for update
                writeup_update_payload = deepcopy(writeup)
                writeup_update_payload['tags'] = new_tags
                
                # Update writeup
                response = api._content_library._writeupsdb.writeups.update_writeups(auth.base_url, auth.get_auth_headers(), writeup['doc_id'], writeup_update_payload)
                
                if response.status_code == 200:
                    results.successful_deletions['writeups'].append({
                        'object_id': writeup['doc_id'],
                        'name': writeup['title'],
                        'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                    })
                    log.success(f'Updated tags for writeup {writeup["title"]}')
                else:
                    raise Exception(f'API returned non-success status: {response.status_code}')
        
        except Exception as e:
            log.exception(f'Failed to process writeup {writeup.get("title", "unknown")}: {e}')
            results.failed_deletions['writeups'].append({
                'object_id': writeup.get('doc_id'),
                'name': writeup.get('title', 'unknown'),
                'error': str(e),
                'tags_attempted': writeup.get('tags', [])
            })
            results.skipped_objects['writeups'] += 1
        
        log.info(metrics.print_iter_metrics())
    
    return results


def process_instance_tag_deletions(config: TagDeletionConfig, instances: List[Dict], results: OperationResults, auth: Auth) -> OperationResults:
    """Process tag deletions for CTEM instance objects"""
    metrics = IterationMetrics(len(instances))
    log.info(f'Processing {len(instances)} CTEM instances...')
    
    for instance in instances:
        try:
            if not object_needs_tag_deletion(instance.get('tags', []), config.tags_to_delete):
                log.debug(f'Instance {instance["title"]} has no tags to delete')
                log.info(metrics.print_iter_metrics())
                continue
            
            original_tags = instance.get('tags', []).copy()
            new_tags = remove_tags_from_object(original_tags, config.tags_to_delete)
            
            if config.dry_run:
                log.info(f'[DRY RUN] Would delete tags from instance {instance["title"]}: {[tag for tag in original_tags if tag in config.tags_to_delete]}')
                results.successful_deletions['ctem_instances'].append({
                    'object_id': instance['cuid'],
                    'name': instance['title'],
                    'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                })
            else:
                # Update instance
                instance_update_payload = {"tags": new_tags}
                response = api._ctem.instance.patch_instance(auth.base_url, auth.get_auth_headers(), instance['cuid'], instance_update_payload)
                
                if response.status_code == 200:
                    results.successful_deletions['ctem_instances'].append({
                        'object_id': instance['cuid'],
                        'name': instance['title'],
                        'removed_tags': [tag for tag in original_tags if tag in config.tags_to_delete]
                    })
                    log.success(f'Updated tags for instance {instance["title"]}')
                else:
                    raise Exception(f'API returned non-success status: {response.status_code}')
        
        except Exception as e:
            log.exception(f'Failed to process instance {instance.get("title", "unknown")}: {e}')
            results.failed_deletions['ctem_instances'].append({
                'object_id': instance.get('cuid'),
                'name': instance.get('title', 'unknown'),
                'error': str(e),
                'tags_attempted': instance.get('tags', [])
            })
            results.skipped_objects['ctem_instances'] += 1
        
        log.info(metrics.print_iter_metrics())
    
    return results


def check_tag_existence_across_all_objects(tag: str, auth: Auth, target_objects: List[str]) -> bool:
    """Check if a tag exists across all object types (for tenant cleanup decision)"""
    all_object_types = ['clients', 'assets', 'reports', 'findings', 'writeups', 'ctem_instances']
    objects_to_check = list(set(all_object_types) - set(target_objects))
    
    # Load objects we didn't process to check for remaining tag instances
    for obj_type in objects_to_check:
        try:
            if obj_type == 'clients':
                clients = []
                if data_utils.get_page_of_clients(auth=auth, clients=clients):
                    for client in clients:
                        if tag in client.get('tags', []):
                            log.info(f"Tag '{tag}' still exists in client: {client['name']}")
                            return True
                            
            elif obj_type == 'assets':
                assets = []
                if data_utils.get_page_of_assets(auth=auth, assets=assets):
                    for asset in assets:
                        if tag in asset.get('tags', []):
                            log.info(f"Tag '{tag}' still exists in asset: {asset['asset']}")
                            return True
                            
            elif obj_type == 'reports':
                reports = []
                if data_utils.get_page_of_reports(page=0, auth=auth, reports=reports):
                    for report in reports:
                        if tag in report.get('tags', []):
                            log.info(f"Tag '{tag}' still exists in report: {report['name']}")
                            return True
                            
            elif obj_type == 'findings':
                # Load findings from all reports
                reports = []
                if data_utils.get_page_of_reports(page=0, auth=auth, reports=reports):
                    for report in reports:
                        if report.get('findings', 0) > 0:
                            findings = []
                            if data_utils.get_page_of_report_findings(report['client_id'], report['id'], page=0, auth=auth, findings=findings):
                                for finding in findings:
                                    if tag in finding.get('tags', []):
                                        log.info(f"Tag '{tag}' still exists in finding: {finding['title']}")
                                        return True
                                        
            elif obj_type == 'writeups':
                writeups = []
                if data_utils.get_writeups(auth=auth, writeups=writeups):
                    for writeup in writeups:
                        if tag in writeup.get('tags', []):
                            log.info(f"Tag '{tag}' still exists in writeup: {writeup['title']}")
                            return True
                            
            elif obj_type == 'ctem_instances':
                instances = []
                if data_utils.get_page_of_instances(auth=auth, instances=instances):
                    for instance in instances:
                        if tag in instance.get('tags', []):
                            log.info(f"Tag '{tag}' still exists in instance: {instance['title']}")
                            return True
                            
        except Exception as e:
            log.warning(f'Error checking {obj_type} for tag existence: {e}')
            # If we can't verify, be conservative and don't delete tenant tag
            return True
    
    return False


def process_tenant_tag_cleanup(config: TagDeletionConfig, results: OperationResults, auth: Auth, load_errors: Dict[str, bool]):
    """Process tenant-level tag cleanup based on operation results and settings"""
    
    if config.ignore_tenant_cleanup:
        log.info('Skipping tenant tag cleanup as requested via --ignore-tenant-cleanup')
        return
    
    if any(load_errors.values()):
        log.warning('Data loading errors detected - skipping tenant tag cleanup for safety')
        return
    
    if config.dry_run:
        log.warning('[DRY RUN] Skipping tenant tag cleanup in dry run mode')
        return
    
    # Determine which tags to check for tenant deletion
    tags_removed_from_objects = set()
    for obj_type_deletions in results.successful_deletions.values():
        for deletion in obj_type_deletions:
            tags_removed_from_objects.update(deletion['removed_tags'])
    
    if not tags_removed_from_objects:
        log.info('No tags were removed from objects - skipping tenant cleanup')
        return
    
    log.info(f'Checking {len(tags_removed_from_objects)} tags for tenant-level cleanup...')
    
    for tag in tags_removed_from_objects:
        try:
            # Determine if we should delete the tenant tag
            should_delete_tenant_tag = False
            
            if len(config.object_types) == 6:  # All object types were processed
                # If we processed all object types, assume it's safe to delete
                should_delete_tenant_tag = True
            else:
                # If we processed specific objects, check remaining objects
                if not check_tag_existence_across_all_objects(tag, auth, config.object_types):
                    should_delete_tenant_tag = True
            
            if should_delete_tenant_tag:
                # Delete tenant tag
                tag_id = f'tag_tenant_{auth.tenant_id}_{tag}'
                response = api._admin.tags.delete_tenant_tag(auth.base_url, auth.get_auth_headers(), auth.tenant_id, tag_id)
                
                if response.status_code == 200 or response.status_code == 404:  # 404 = already deleted
                    results.tenant_tags_removed.append(tag)
                    log.success(f'Removed tenant tag: {tag}')
                else:
                    results.tenant_tags_failed.append({
                        'tag': tag,
                        'error': f'HTTP {response.status_code}'
                    })
                    log.error(f'Failed to remove tenant tag {tag}: {response.status_code}')
            else:
                log.info(f'Tag "{tag}" still exists in other objects - keeping tenant tag')
                
        except Exception as e:
            log.exception(f'Error processing tenant tag cleanup for "{tag}": {e}')
            results.tenant_tags_failed.append({
                'tag': tag,
                'error': str(e)
            })


def generate_failure_report(config: TagDeletionConfig, results: OperationResults, load_errors: Dict[str, bool]):
    """Generate a recovery file for failed operations"""
    failed_tags = set()
    
    # Collect tags that failed to be removed from objects
    for obj_type_failures in results.failed_deletions.values():
        for failure in obj_type_failures:
            failed_tags.update(failure.get('tags_attempted', []))
    
    # Add tags that failed tenant cleanup
    for tenant_failure in results.tenant_tags_failed:
        failed_tags.add(tenant_failure['tag'])
    
    # Add tags that couldn't be processed due to load errors
    if any(load_errors.values()):
        failed_tags.update(config.tags_to_delete)  # All tags if we had load errors
    
    if not failed_tags:
        log.info('No failures detected - no recovery file needed')
        return
    
    # Generate timestamped filename
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    recovery_filename = f'failed_tags_{timestamp}.csv'
    
    try:
        with open(recovery_filename, 'w', newline='', encoding='utf-8') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(['tag'])  # Header
            for tag in sorted(failed_tags):
                writer.writerow([tag])
        
        log.info(f'Generated recovery file: {recovery_filename}')
        log.info(f'This file contains {len(failed_tags)} tags that failed to be deleted')
        
    except Exception as e:
        log.exception(f'Failed to generate recovery file: {e}')


def print_operation_summary(config: TagDeletionConfig, results: OperationResults, load_errors: Dict[str, bool]):
    """Print comprehensive operation summary"""
    log.info('\n' + '='*80)
    log.info('OPERATION SUMMARY')
    log.info('='*80)
    
    # Configuration summary
    log.info(f'Mode: {"DRY RUN" if config.dry_run else "LIVE"}')
    log.info(f'Objects processed: {", ".join(config.object_types)}')
    log.info(f'Tenant cleanup: {"DISABLED" if config.ignore_tenant_cleanup else "ENABLED"}')
    log.info(f'Tags to delete: {len(config.tags_to_delete)}')
    
    # Data loading summary
    log.info('\nData Loading Results:')
    for obj_type, has_error in load_errors.items():
        status = 'FAILED' if has_error else 'SUCCESS'
        log.info(f'  {obj_type.title()}: {status}')
    
    # Successful deletions
    total_successful = sum(len(deletions) for deletions in results.successful_deletions.values())
    log.info(f'\nSuccessful Tag Deletions: {total_successful} objects updated')
    for obj_type, deletions in results.successful_deletions.items():
        if deletions:
            log.info(f'  {obj_type.title()}: {len(deletions)} objects')
    
    # Failed deletions
    total_failed = sum(len(failures) for failures in results.failed_deletions.values())
    if total_failed > 0:
        log.warning(f'\nFailed Tag Deletions: {total_failed} objects failed')
        for obj_type, failures in results.failed_deletions.items():
            if failures:
                log.warning(f'  {obj_type.title()}: {len(failures)} objects')
    
    # Skipped objects
    total_skipped = sum(results.skipped_objects.values())
    if total_skipped > 0:
        log.warning(f'\nSkipped Objects: {total_skipped} objects skipped due to errors')
        for obj_type, count in results.skipped_objects.items():
            if count > 0:
                log.warning(f'  {obj_type.title()}: {count} objects')
    
    # Tenant cleanup results
    if not config.ignore_tenant_cleanup and not config.dry_run:
        log.info(f'\nTenant Tag Cleanup:')
        log.info(f'  Tags removed: {len(results.tenant_tags_removed)}')
        if results.tenant_tags_removed:
            for tag in results.tenant_tags_removed:
                log.info(f'    - {tag}')
        
        if results.tenant_tags_failed:
            log.warning(f'  Tags failed: {len(results.tenant_tags_failed)}')
            for failure in results.tenant_tags_failed:
                log.warning(f'    - {failure["tag"]}: {failure["error"]}')
    
    log.info('='*80)


def main():
    """Main execution function"""
    # Print script information
    for i in settings.script_info:
        print(i)
    
    # Parse CLI arguments
    cli_args = parse_cli_arguments()
    
    # Load configuration from config.yaml
    with open("config.yaml", 'r') as f:
        config_yaml = yaml.safe_load(f)
    
    # Load and merge configuration (CLI args take precedence over config.yaml)
    config = load_and_merge_config(cli_args, config_yaml)
    
    # Load tags from CSV
    config.tags_to_delete = load_tags_from_csv(config.csv_file)
    
    # Create auth args with merged configuration
    auth_args = {
        'instance_url': config.instance_url,
        'username': config.username,
        'password': config.password
    }
    
    # Authenticate
    auth = Auth(auth_args)
    auth.handle_authentication()
    log.info(f'Authenticated to {auth.base_url} on tenant {auth.tenant_id}')
    
    # Preview mode confirmation
    if config.dry_run:
        log.warning('DRY RUN MODE - No changes will be made')
        log.info(f'Tags to delete: {", ".join(config.tags_to_delete)}')
        log.info(f'Object types: {", ".join(config.object_types)}')
        if not input.continue_check('Proceed with dry run?'):
            log.info('Dry run cancelled')
            exit()
    else:
        # Safety confirmation for live mode
        log.warning(f'LIVE MODE - Will permanently delete {len(config.tags_to_delete)} tags')
        log.info(f'Tags: {", ".join(config.tags_to_delete)}')
        log.info(f'Object types: {", ".join(config.object_types)}')
        if not input.continue_check('This operation cannot be undone. Continue?'):
            log.info('Operation cancelled')
            exit()
    
    # Load objects for deletion
    objects = load_objects_for_deletion(config.object_types, auth)
    
    # Check for load errors
    if any(objects.load_errors.values()):
        log.warning('Some objects failed to load. See log for details.')
        if not input.continue_check('Proceed with partial data?'):
            log.info('Operation cancelled due to data loading errors')
            exit()
    
    # Process tag deletions
    results = process_tag_deletions(config, objects, auth)
    
    # Process tenant cleanup
    process_tenant_tag_cleanup(config, results, auth, objects.load_errors)
    
    # Generate failure report if needed
    generate_failure_report(config, results, objects.load_errors)
    
    # Print comprehensive summary
    print_operation_summary(config, results, objects.load_errors)
    
    log.info('Operation completed. Check log file for detailed information.')


if __name__ == '__main__':
    main()