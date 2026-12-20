#!/bin/sh

set -e

. /usr/share/openmediavault/scripts/helper-functions

SERVICE_XPATH="/config/services/pwmfan"

if omv_config_exists "${SERVICE_XPATH}"; then
    if ! omv_config_exists "${SERVICE_XPATH}/nvme_drives"; then
        omv_config_add_key "${SERVICE_XPATH}" "nvme_drives" ""
    fi
    if ! omv_config_exists "${SERVICE_XPATH}/pwm_invert"; then
        omv_config_add_key "${SERVICE_XPATH}" "pwm_invert" "0"
    fi
fi

exit 0
