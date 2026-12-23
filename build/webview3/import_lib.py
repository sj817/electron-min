#!/usr/bin/env python3
# Copyright (c) 2026 Anthropic, PBC.
# Use of this source code is governed by the MIT license that can be
# found in the LICENSE file.
"""Makes an import library: import_lib.py LINKER DEF LIB"""

import os
import subprocess
import sys

linker, definitions, library = sys.argv[1:]
sys.exit(subprocess.call([
    os.path.normpath(linker), '/lib', '/nologo', '/machine:x64',
    '/def:' + definitions, '/out:' + library
]))
