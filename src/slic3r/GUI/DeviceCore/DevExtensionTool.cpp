#include "DevExtensionTool.h"
#include "DevUtil.h"

#include <memory>
#include <map>
#include <string>
#include <nlohmann/json.hpp>

namespace Slic3r
{

DevExtensionTool::DevExtensionTool(MachineObject* obj) : m_owner(obj)
{
    m_mount_3dp = MOUNT_NOT_MOUNTED;
    m_calib = CALIB_NONE;
    m_tool_type = TOOL_TYPE_EMPTY;
}

void DevExtensionToolParser::ParseOpcpToolModule(const nlohmann::json* tool_module, std::weak_ptr<DevExtensionTool> extension_tool)
{
    auto ext_tool = extension_tool.lock();
    if (!ext_tool)
        return;
    ext_tool->m_tool_type = DevExtensionTool::TOOL_TYPE_EMPTY;
    ext_tool->m_mount_3dp = DevExtensionTool::MOUNT_NOT_MOUNTED;
    if (!tool_module || !tool_module->is_object())
        return;

    static const std::map<std::string, DevExtensionTool::ToolType> s_kinds = {
        {"cutter", DevExtensionTool::TOOL_TYPE_CUT_CP00},
        {"laser", DevExtensionTool::TOOL_TYPE_LASER_LB00},
        {"fan", DevExtensionTool::TOOL_TYPE_FAN_F000}};
    if (const auto kind_it = tool_module->find("kind"); kind_it != tool_module->end() && kind_it->is_string())
        if (const auto kind = s_kinds.find(kind_it->get<std::string>()); kind != s_kinds.end())
            ext_tool->m_tool_type = kind->second;
    if (const auto mounted_it = tool_module->find("mounted"); mounted_it != tool_module->end() && mounted_it->is_boolean())
        ext_tool->m_mount_3dp = mounted_it->get<bool>() ? DevExtensionTool::MOUNT_MOUNTED : DevExtensionTool::MOUNT_NOT_MOUNTED;
}

}