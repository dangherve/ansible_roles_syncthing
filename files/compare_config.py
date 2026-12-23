#!/usr/bin/env python3
"""Compare Ansible's desired XML against Syncthing's expanded active XML.

Return only a status (0 matches, 1 differs, 2 invalid input), never configuration
values. The template is authoritative for managed fields and memberships.
"""
import json
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

# These child collections are authoritative even if the desired list is empty.
KEYED = {
    'configuration': {'folder': 'id', 'device': 'id'},
    'folder': {'device': 'id'},
    'versioning': {'param': 'key'},
}
LISTS = {
    'device': {'address'},
    'options': {'listenAddress', 'globalAnnounceServer', 'stunServer'},
}


def keyed_children(parent, tag, key):
    children = parent.findall(tag)
    result = {child.get(key): child for child in children}
    if None in result or len(result) != len(children):
        raise ValueError('invalid XML collection')
    return result


def text(element):
    return (element.text or '') if element is not None else ''


def versioning_type(element):
    return element.get('type', '') if element is not None else ''


def matches(desired, actual):
    if actual is None or actual.tag != desired.tag:
        return False

    for key, value in desired.attrib.items():
        # Syncthing may omit an empty type or false introducer attribute.
        default = {'type': '', 'introducer': 'false'}.get(key)
        if actual.get(key, default) != value:
            return False

    if not list(desired):
        if desired.tag == 'minDiskFree':
            try:
                if Decimal(text(desired)) != Decimal(text(actual)):
                    return False
            except InvalidOperation:
                return False
        elif text(desired) != text(actual):
            return False

    # Unlike unmanaged defaults, removals from authoritative collections must
    # be detected. Compare keyed elements independent of Syncthing's ordering.
    keyed = KEYED.get(desired.tag, {})
    lists = LISTS.get(desired.tag, set())
    for tag, key in keyed.items():
        wanted, existing = keyed_children(desired, tag, key), keyed_children(actual, tag, key)
        if wanted.keys() != existing.keys():
            return False
        if not all(matches(child, existing[k]) for k, child in wanted.items()):
            return False
    for tag in lists:
        if Counter(map(text, desired.findall(tag))) != Counter(map(text, actual.findall(tag))):
            return False

    # Omitted/empty versioning is explicitly disabled, not unmanaged.
    if desired.tag == 'folder':
        wanted, existing = desired.find('versioning'), actual.find('versioning')
        if versioning_type(wanted) != versioning_type(existing):
            return False
        if versioning_type(wanted) and not matches(wanted, existing):
            return False

    for child in desired:
        if child.tag in keyed or child.tag in lists or (desired.tag == 'folder' and child.tag == 'versioning'):
            continue
        candidates = actual.findall(child.tag)
        # Empty optional strings may be absent in serialized configuration.
        if not candidates and child.tag in {'encryptionPassword', 'user', 'password', 'fsPath'} and not text(child):
            continue
        if len(candidates) != 1 or not matches(child, candidates[0]):
            return False
    return True


def equivalent(desired_xml, actual_xml):
    desired, actual = ET.fromstring(desired_xml), ET.fromstring(actual_xml)
    if desired.tag != 'configuration' or actual.tag != 'configuration':
        raise ValueError('invalid configuration XML')
    return matches(desired, actual)


if __name__ == '__main__':
    try:
        request = json.load(sys.stdin)
        sys.exit(0 if equivalent(request['desired'], request['actual']) else 1)
    except (ValueError, KeyError, TypeError, ET.ParseError):
        # Never print configuration, even when XML parsing fails.
        sys.exit(2)
