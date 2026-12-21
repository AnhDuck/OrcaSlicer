#include "DevFilaAmsSetting.h"
#include "DevUtil.h"
#include "slic3r/GUI/DeviceCore/DevCtrl.h"
#include <nlohmann/json.hpp>
#include <string>

namespace Slic3r {

void DevAmsSystemSetting::Reset()
{
    m_enable_detect_on_insert.reset();
    SetDetectOnPowerupEnabled(false);
    SetDetectRemainEnabled(false);
    SetAutoRefillEnabled(false);
}

void DevAmsSystemFirmwareSwitch::Reset()
{
    m_status.clear();
    m_current_firmware_run = DevAmsSystemFirmware();
    m_current_firmware_sel = DevAmsSystemFirmware();
    m_firmwares.clear();
}

void DevAmsSystemFirmwareSwitch::ParseFirmwareSwitch(const nlohmann::json& j)
{
    if (!m_ctrl_switching.CheckCanUpdateData(j.contains("upgrade") ? j["upgrade"] :j)) {
        return;
    }

    if (j.contains("print")) {
        const auto& print_jj = j["print"];
        if (print_jj.contains("upgrade_state")) {
            const auto& upgrade_jj = print_jj["upgrade_state"];
            if (upgrade_jj.contains("mc_for_ams_firmware")) {
                const auto& mc_for_ams_firmware_jj = upgrade_jj["mc_for_ams_firmware"];
                if (mc_for_ams_firmware_jj.contains("firmware")) {
                    m_firmwares.clear();
                    const auto& firmwares = mc_for_ams_firmware_jj["firmware"];
                    for (auto item : firmwares) {
                        DevAmsSystemFirmware firmware;
                        DevJsonValParser::ParseVal(item, "id", firmware.m_firmare_idx);
                        DevJsonValParser::ParseVal(item, "name", firmware.m_name);
                        DevJsonValParser::ParseVal(item, "version", firmware.m_version);
                        m_firmwares[firmware.m_firmare_idx] = firmware;
                    }
                }

                if (mc_for_ams_firmware_jj.contains("current_firmware_id")) {
                    int idx = DevJsonValParser::GetVal(mc_for_ams_firmware_jj, "current_firmware_id", -1);
                    if (m_firmwares.count(idx) != 0) {
                        m_current_firmware_sel = m_firmwares[idx];
                    } else {
                        m_current_firmware_sel = DevAmsSystemFirmware();
                    }
                }

                if (mc_for_ams_firmware_jj.contains("current_run_firmware_id")) {
                    auto idx = DevJsonValParser::GetVal(mc_for_ams_firmware_jj, "current_run_firmware_id", IDX_DC);
                    if (m_firmwares.count(idx) != 0) {
                        m_current_firmware_run = m_firmwares[idx];
                    } else {
                        m_current_firmware_run = DevAmsSystemFirmware();
                    }
                }

                DevJsonValParser::ParseVal(mc_for_ams_firmware_jj, "status", m_status);
            }
        }
    }
}

void DevAmsSystemFirmwareSwitch::ParseOpcpUnitFirmware(const nlohmann::json* unit_firmware)
{
    // A status, which names no command, waits until a switch the Slicer asked for has had time to start.
    if (!m_ctrl_switching.CheckCanUpdateData(nlohmann::json::object()))
        return;

    m_status.clear();
    m_firmwares.clear();
    m_current_firmware_sel = DevAmsSystemFirmware();
    m_current_firmware_run = DevAmsSystemFirmware();
    if (!unit_firmware || !unit_firmware->is_object())
        return;

    if (const auto list_it = unit_firmware->find("list"); list_it != unit_firmware->end() && list_it->is_array()) {
        for (const auto& item : *list_it) {
            const auto id_it = item.is_object() ? item.find("id") : item.end();
            if (!item.is_object() || id_it == item.end() || !id_it->is_number_integer() || id_it->get<int>() < 0)
                continue;
            DevAmsSystemFirmware firmware;
            firmware.m_firmare_idx = static_cast<DevAmsSystemIdx>(id_it->get<int>());
            if (const auto name_it = item.find("name"); name_it != item.end() && name_it->is_string())
                firmware.m_name = name_it->get<std::string>();
            if (const auto version_it = item.find("version"); version_it != item.end() && version_it->is_string())
                firmware.m_version = version_it->get<std::string>();
            m_firmwares[firmware.m_firmare_idx] = firmware;
        }
    }
    const auto listed = [this, unit_firmware](const char* key) {
        const auto it = unit_firmware->find(key);
        const int  id = it != unit_firmware->end() && it->is_number_integer() ? it->get<int>() : IDX_DC;
        const auto firmware = m_firmwares.find(id);
        return firmware != m_firmwares.end() ? firmware->second : DevAmsSystemFirmware();
    };
    m_current_firmware_sel = listed("selected");
    m_current_firmware_run = listed("running");
    if (const auto status_it = unit_firmware->find("status"); status_it != unit_firmware->end() && status_it->is_string())
        m_status = status_it->get<std::string>();
}

}