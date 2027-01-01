#!/bin/zsh
# Build _stroke_native.abi3.so (arm64 + x86_64) and copy it into both plugins.
# Needs Apple's command line tools and the headers of a python.org Python >= 3.10.
set -e
cd "${0:A:h}"
include=${PYTHON_INCLUDE:-$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["include"])')}
# The SDK beside the active compiler: a newer one of the command line tools may
# hold architectures its linker does not know.
sdk=$(xcode-select -p)/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk
[[ -d "$sdk" ]] || sdk=$(xcrun --show-sdk-path)
# No fused multiply-adds, no pow(x, 2) -> x*x and no sin + cos -> sincos, which
# rounds differently: results match Python's bit for bit.
xcrun clang -isysroot "$sdk" -O2 -ffp-contract=off -fno-builtin-pow -fno-builtin-sin -fno-builtin-cos -Wall -Wextra -Wno-unused-parameter \
  -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 \
  -bundle -undefined dynamic_lookup -I"$include" \
  stroke_native.c -o _stroke_native.abi3.so
codesign --force --sign - _stroke_native.abi3.so
for plugin in VariableStrokeTool.glyphsTool VariableStrokeExport.glyphsFilter; do
  cp _stroke_native.abi3.so "../$plugin/Contents/Resources/"
done
mv _stroke_native.abi3.so ..
