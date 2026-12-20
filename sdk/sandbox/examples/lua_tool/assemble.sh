#!/bin/sh
set -eu

for package in *.apk; do
    tar -xzf "$package" usr
done
mkdir app
cp usr/bin/lua5.4 app/lua
cp -L usr/lib/liblua-5.4.so.0 usr/lib/libreadline.so.8 usr/lib/libncursesw.so.6 usr/lib/lua/5.4/cjson.so app/
LD_LIBRARY_PATH=./app ./usr/bin/luac5.4 -s -o app/report.luac report.lua
