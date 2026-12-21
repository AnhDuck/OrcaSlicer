#include "DevExtruderSystem.h"
#include "DevFilaSystem.h"
#include "DevFilaSwitch.h"
#include "DevUtil.h"

#include "slic3r/GUI/DeviceManager.hpp"
#include <boost/log/trivial.hpp>
#include <optional>
#include <string>
#include <vector>
#include "slic3r/GUI/DeviceCore/DevDefs.h"
#include <nlohmann/json.hpp>

namespace Slic3r {

DevFilaSwitch::DevFilaSwitch(MachineObject *owner) { m_owner = owner; }

void DevFilaSwitch::Reset()
{
    m_is_installed = false;
    m_in_a_has_filament.reset();
    m_in_b_has_filament.reset();
    m_in_a_slot.reset();
    m_in_b_slot.reset();
    m_out_a_extruder_id.reset();
    m_out_b_extruder_id.reset();
    m_cali_status = CaliStatus::CALI_IDLE;
}

bool DevFilaSwitch::IsReady() const
{
    if (!m_is_installed) {
        BOOST_LOG_TRIVIAL(debug) << "[FilaSwitch] IsReady: not installed";
        return false;
    }

    const auto& ams_list = m_owner->GetFilaSystem()->GetAmsList();
    for (const auto& ams_item : ams_list) {
        if (ams_item.second->GetBindedExtruderSet().size() == 0) { return false; }
        if (!ams_item.second->GetSwitcherPos().has_value()) {
            return false;
        }
    }

    return true;
}

std::optional<DevAmsTray> DevFilaSwitch::GetInA_Slot() const
{
    auto ams_id_opt = GetInA_SlotId();
    if (m_owner && ams_id_opt.has_value()) { return m_owner->get_tray(std::to_string(ams_id_opt->first), std::to_string(ams_id_opt->first)); }

    return std::nullopt;
}

std::optional<DevAmsTray> DevFilaSwitch::GetInB_Slot() const
{
    auto ams_id_opt = GetInB_SlotId();
    if (m_owner && ams_id_opt.has_value()) { return m_owner->get_tray(std::to_string(ams_id_opt->first), std::to_string(ams_id_opt->first)); }

    return std::nullopt;
}

std::optional<DevExtder> DevFilaSwitch::GetOutA_Extruder() const
{
    auto ext_id_opt = GetOutA_ExtruderId();
    if (m_owner && ext_id_opt.has_value()) { return m_owner->GetExtderSystem()->GetExtderById(ext_id_opt.value()); }

    return std::nullopt;
}

std::optional<DevExtder> DevFilaSwitch::GetOutB_Extruder() const
{
    auto ext_id_opt = GetOutB_ExtruderId();
    if (m_owner && ext_id_opt.has_value()) { return m_owner->GetExtderSystem()->GetExtderById(ext_id_opt.value()); }

    return std::nullopt;
}

}; // namespace Slic3r