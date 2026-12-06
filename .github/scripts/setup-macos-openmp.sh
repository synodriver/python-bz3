#!/usr/bin/env bash
set -euo pipefail

# This LLVM OpenMP release supports Apple Clang from Xcode 16.3 through 26.3.
export DEVELOPER_DIR=/Applications/Xcode_26.3.app/Contents/Developer
xcrun clang --version

archive="$RUNNER_TEMP/openmp-19.1.5-darwin20-Release.tar.gz"
curl --fail --location --retry 3 --silent --show-error \
    "https://mac.r-project.org/openmp/${archive##*/}" --output "$archive"
echo "b5cb9ea68b217f165f84e0d1aef115b11524ba5513c14517da52fc40e61ef4ea  $archive" | shasum -a 256 -c -

# Use the dylib's install name so delocate can find and bundle it in each wheel.
sudo tar -xzf "$archive" -C / usr/local/include/omp.h usr/local/lib/libomp.dylib
xcrun lipo /usr/local/lib/libomp.dylib -verify_arch x86_64 arm64
{
    echo "DEVELOPER_DIR=$DEVELOPER_DIR"
    echo "MACOSX_DEPLOYMENT_TARGET=11.0"
    echo "CPPFLAGS=-I/usr/local/include ${CPPFLAGS:-}"
    echo "LDFLAGS=-L/usr/local/lib ${LDFLAGS:-}"
} >> "$GITHUB_ENV"
