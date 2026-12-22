// Copyright (c) 2026 XtraCube
// H3Loader: the code that read this struct from FusionCore's launcher app is gone; h3_config.cpp fills it.
#include <fusion_config.h>
#include <logger.h>

#define TAG "FusionConfig"

void fusion_print_config(const FusionConfig &config)
{
    log_format(LogLevel::DEBUG, TAG, "Use Original libunity.so: {}", config.useOriginalLibUnity);
    log_format(LogLevel::DEBUG, TAG, "Game Library Directory: {}", config.gameLibraryDirectory);
    log_format(LogLevel::DEBUG, TAG, "App Library Directory: {}", config.appLibraryDirectory);
    log_format(LogLevel::DEBUG, TAG, "App Data Directory: {}", config.appDataDirectory);
    log_format(LogLevel::DEBUG, TAG, "Code Cache Directory: {}", config.codeCacheDirectory);
    log_format(LogLevel::DEBUG, TAG, "BepInEx Path: {}", config.bepInExDirectory);
    log_format(LogLevel::DEBUG, TAG, "Dotnet Path: {}", config.dotnetDirectory);
    log_format(LogLevel::DEBUG, TAG, "Unity Data Directory: {}", config.unityDataDirectory);
    log_format(LogLevel::DEBUG, TAG, "Unity Version: {}", config.unityVersion);
}
