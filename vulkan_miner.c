#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>

// Объявления структур GpuParams, GpuResult и статического массива SHA256_K с инициализацией переменных состояния Vulkan.

static PFN_vkGetInstanceProcAddr pfn_vkGetInstanceProcAddr = NULL;
static PFN_vkCreateInstance pfn_vkCreateInstance = NULL;
static PFN_vkDestroyInstance pfn_vkDestroyInstance = NULL;
static PFN_vkEnumeratePhysicalDevices pfn_vkEnumeratePhysicalDevices = NULL;
static PFN_vkGetPhysicalDeviceQueueFamilyProperties pfn_vkGetPhysicalDeviceQueueFamilyProperties = NULL;
static PFN_vkGetPhysicalDeviceMemoryProperties pfn_vkGetPhysicalDeviceMemoryProperties = NULL;
static PFN_vkCreateDevice pfn_vkCreateDevice = NULL;
static PFN_vkDestroyDevice pfn_vkDestroyDevice = NULL;
static PFN_vkGetDeviceQueue pfn_vkGetDeviceQueue = NULL;
static PFN_vkCreateBuffer pfn_vkCreateBuffer = NULL;
static PFN_vkDestroyBuffer pfn_vkDestroyBuffer = NULL;
static PFN_vkGetBufferMemoryRequirements pfn_vkGetBufferMemoryRequirements = NULL;
static PFN_vkAllocateMemory pfn_vkAllocateMemory = NULL;
static PFN_vkFreeMemory pfn_vkFreeMemory = NULL;
static PFN_vkBindBufferMemory pfn_vkBindBufferMemory = NULL;
static PFN_vkMapMemory pfn_vkMapMemory = NULL;
static PFN_vkUnmapMemory pfn_vkUnmapMemory = NULL;
static PFN_vkCreateShaderModule pfn_vkCreateShaderModule = NULL;
static PFN_vkDestroyShaderModule pfn_vkDestroyShaderModule = NULL;
static PFN_vkCreateDescriptorSetLayout pfn_vkCreateDescriptorSetLayout = NULL;
static PFN_vkDestroyDescriptorSetLayout pfn_vkDestroyDescriptorSetLayout = NULL;
static PFN_vkCreatePipelineLayout pfn_vkCreatePipelineLayout = NULL;
static PFN_vkDestroyPipelineLayout pfn_vkDestroyPipelineLayout = NULL;
static PFN_vkCreateComputePipelines pfn_vkCreateComputePipelines = NULL;
static PFN_vkDestroyPipeline pfn_vkDestroyPipeline = NULL;
static PFN_vkCreateDescriptorPool pfn_vkCreateDescriptorPool = NULL;
static PFN_vkDestroyDescriptorPool pfn_vkDestroyDescriptorPool = NULL;
static PFN_vkAllocateDescriptorSets pfn_vkAllocateDescriptorSets = NULL;
static PFN_vkUpdateDescriptorSets pfn_vkUpdateDescriptorSets = NULL;
static PFN_vkCreateCommandPool pfn_vkCreateCommandPool = NULL;
static PFN_vkDestroyCommandPool pfn_vkDestroyCommandPool = NULL;
static PFN_vkAllocateCommandBuffers pfn_vkAllocateCommandBuffers = NULL;
static PFN_vkBeginCommandBuffer pfn_vkBeginCommandBuffer = NULL;
static PFN_vkEndCommandBuffer pfn_vkEndCommandBuffer = NULL;
static PFN_vkCmdBindPipeline pfn_vkCmdBindPipeline = NULL;
static PFN_vkCmdBindDescriptorSets pfn_vkCmdBindDescriptorSets = NULL;
static PFN_vkCmdDispatch pfn_vkCmdDispatch = NULL;
static PFN_vkQueueSubmit pfn_vkQueueSubmit = NULL;
static PFN_vkQueueWaitIdle pfn_vkQueueWaitIdle = NULL;

static uint32_t find_mem_type(uint32_t type_filter, VkMemoryPropertyFlags props) {
    VkPhysicalDeviceMemoryProperties mp;
    pfn_vkGetPhysicalDeviceMemoryProperties(g_phys, &mp);
    for (uint32_t i = 0; i < mp.memoryTypeCount; i++) {
        if ((type_filter & (1u << i)) && (mp.memoryTypes[i].propertyFlags & props) == props) {
            return i;
        }
    }
    return 0;
}

static int create_storage_buf(VkDeviceSize sz, VkBuffer *buf, VkDeviceMemory *mem) {
    VkBufferCreateInfo bi = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = sz,
        .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE
    };
    if (pfn_vkCreateBuffer(g_dev, &bi, NULL, buf) != VK_SUCCESS) return 0;
    VkMemoryRequirements req;
    pfn_vkGetBufferMemoryRequirements(g_dev, *buf, &req);
    VkMemoryAllocateInfo ai = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = req.size,
        .memoryTypeIndex = find_mem_type(req.memoryTypeBits,
            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)
    };
    if (pfn_vkAllocateMemory(g_dev, &ai, NULL, mem) != VK_SUCCESS) return 0;
    pfn_vkBindBufferMemory(g_dev, *buf, *mem, 0);
    return 1;
}

#define LOAD_VK(fn) pfn_##fn = (PFN_##fn)pfn_vkGetInstanceProcAddr(g_inst, #fn); if (!pfn_##fn) return 0

int gpu_init(const uint8_t *spv_code, size_t spv_size) {
    if (g_ready) return 1;
    void *lib = dlopen("libvulkan.so", RTLD_NOW | RTLD_LOCAL);
    if (!lib) return 0;

    pfn_vkGetInstanceProcAddr = (PFN_vkGetInstanceProcAddr)dlsym(lib, "vkGetInstanceProcAddr");
    if (!pfn_vkGetInstanceProcAddr) return 0;
    pfn_vkCreateInstance = (PFN_vkCreateInstance)pfn_vkGetInstanceProcAddr(NULL, "vkCreateInstance");
    if (!pfn_vkCreateInstance) return 0;

    VkApplicationInfo app_info = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "BLT_GPU",
        .apiVersion = VK_API_VERSION_1_0
    };
    VkInstanceCreateInfo ici = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &app_info
    };
    if (pfn_vkCreateInstance(&ici, NULL, &g_inst) != VK_SUCCESS) return 0;

    LOAD_VK(vkDestroyInstance);
    LOAD_VK(vkEnumeratePhysicalDevices);
    LOAD_VK(vkGetPhysicalDeviceQueueFamilyProperties);
    LOAD_VK(vkGetPhysicalDeviceMemoryProperties);
    LOAD_VK(vkCreateDevice);
    LOAD_VK(vkDestroyDevice);
    LOAD_VK(vkGetDeviceQueue);
    LOAD_VK(vkCreateBuffer);
    LOAD_VK(vkDestroyBuffer);
    LOAD_VK(vkGetBufferMemoryRequirements);
    LOAD_VK(vkAllocateMemory);
    LOAD_VK(vkFreeMemory);
    LOAD_VK(vkBindBufferMemory);
    LOAD_VK(vkMapMemory);
    LOAD_VK(vkUnmapMemory);
    LOAD_VK(vkCreateShaderModule);
    LOAD_VK(vkDestroyShaderModule);
    LOAD_VK(vkCreateDescriptorSetLayout);
    LOAD_VK(vkDestroyDescriptorSetLayout);
    LOAD_VK(vkCreatePipelineLayout);
    LOAD_VK(vkDestroyPipelineLayout);
    LOAD_VK(vkCreateComputePipelines);
    LOAD_VK(vkDestroyPipeline);
    LOAD_VK(vkCreateDescriptorPool);
    LOAD_VK(vkDestroyDescriptorPool);
    LOAD_VK(vkAllocateDescriptorSets);
    LOAD_VK(vkUpdateDescriptorSets);
    LOAD_VK(vkCreateCommandPool);
    LOAD_VK(vkDestroyCommandPool);
    LOAD_VK(vkAllocateCommandBuffers);
    LOAD_VK(vkBeginCommandBuffer);
    LOAD_VK(vkEndCommandBuffer);
    LOAD_VK(vkCmdBindPipeline);
    LOAD_VK(vkCmdBindDescriptorSets);
    LOAD_VK(vkCmdDispatch);
    LOAD_VK(vkQueueSubmit);
    LOAD_VK(vkQueueWaitIdle);

    uint32_t dev_cnt = 0;
    pfn_vkEnumeratePhysicalDevices(g_inst, &dev_cnt, NULL);
    if (dev_cnt == 0) return 0;
    VkPhysicalDevice devs[4];
    if (dev_cnt > 4) dev_cnt = 4;
    pfn_vkEnumeratePhysicalDevices(g_inst, &dev_cnt, devs);
    g_phys = devs[0];

    uint32_t q_cnt = 0;
    pfn_vkGetPhysicalDeviceQueueFamilyProperties(g_phys, &q_cnt, NULL);
    VkQueueFamilyProperties qprops[16];
    if (q_cnt > 16) q_cnt = 16;
    pfn_vkGetPhysicalDeviceQueueFamilyProperties(g_phys, &q_cnt, qprops);
    g_qfam = 0;
    for (uint32_t i = 0; i < q_cnt; i++) {
        if (qprops[i].queueFlags & VK_QUEUE_COMPUTE_BIT) { g_qfam = i; break; }
    }

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = g_qfam,
        .queueCount = 1,
        .pQueuePriorities = &prio
    };
    VkDeviceCreateInfo dci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &qci
    };
    if (pfn_vkCreateDevice(g_phys, &dci, NULL, &g_dev) != VK_SUCCESS) return 0;
    pfn_vkGetDeviceQueue(g_dev, g_qfam, 0, &g_queue);

    if (!create_storage_buf(sizeof(GpuParams), &g_param_buf, &g_param_mem)) return 0;
    if (!create_storage_buf(sizeof(GpuResult), &g_res_buf, &g_res_mem)) return 0;
    pfn_vkMapMemory(g_dev, g_param_mem, 0, sizeof(GpuParams), 0, &g_param_ptr);
    pfn_vkMapMemory(g_dev, g_res_mem, 0, sizeof(GpuResult), 0, &g_res_ptr);

    VkShaderModuleCreateInfo smci = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize = spv_size,
        .pCode = (const uint32_t *)spv_code
    };
    if (pfn_vkCreateShaderModule(g_dev, &smci, NULL, &g_shader) != VK_SUCCESS) return 0;
    return 1;
}

static int setup_pipeline_and_cmd(void) {
    VkDescriptorSetLayoutBinding bindings[2] = {
        { .binding = 0, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .descriptorCount = 1, .stageFlags = VK_SHADER_STAGE_COMPUTE_BIT },
        { .binding = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .descriptorCount = 1, .stageFlags = VK_SHADER_STAGE_COMPUTE_BIT }
    };
    VkDescriptorSetLayoutCreateInfo dslci = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount = 2,
        .pBindings = bindings
    };
    if (pfn_vkCreateDescriptorSetLayout(g_dev, &dslci, NULL, &g_dsl) != VK_SUCCESS) return 0;

    VkPipelineLayoutCreateInfo plci = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .setLayoutCount = 1,
        .pSetLayouts = &g_dsl
    };
    if (pfn_vkCreatePipelineLayout(g_dev, &plci, NULL, &g_pl) != VK_SUCCESS) return 0;

    VkComputePipelineCreateInfo cpci = {
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .stage = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
            .stage = VK_SHADER_STAGE_COMPUTE_BIT,
            .module = g_shader,
            .pName = "main"
        },
        .layout = g_pl
    };
    if (pfn_vkCreateComputePipelines(g_dev, VK_NULL_HANDLE, 1, &cpci, NULL, &g_pipe) != VK_SUCCESS) return 0;

    VkDescriptorPoolSize dps = { .type = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .descriptorCount = 2 };
    VkDescriptorPoolCreateInfo dpci = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
        .maxSets = 1,
        .poolSizeCount = 1,
        .pPoolSizes = &dps
    };
    if (pfn_vkCreateDescriptorPool(g_dev, &dpci, NULL, &g_dpool) != VK_SUCCESS) return 0;

    VkDescriptorSetAllocateInfo dsai = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
        .descriptorPool = g_dpool,
        .descriptorSetCount = 1,
        .pSetLayouts = &g_dsl
    };
    if (pfn_vkAllocateDescriptorSets(g_dev, &dsai, &g_dset) != VK_SUCCESS) return 0;

    VkDescriptorBufferInfo dbi0 = { .buffer = g_param_buf, .offset = 0, .range = sizeof(GpuParams) };
    VkDescriptorBufferInfo dbi1 = { .buffer = g_res_buf,   .offset = 0, .range = sizeof(GpuResult) };
    VkWriteDescriptorSet writes[2] = {
        { .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = g_dset, .dstBinding = 0, .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &dbi0 },
        { .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = g_dset, .dstBinding = 1, .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &dbi1 }
    };
    pfn_vkUpdateDescriptorSets(g_dev, 2, writes, 0, NULL);

    VkCommandPoolCreateInfo cmd_pci = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,
        .queueFamilyIndex = g_qfam
    };
    if (pfn_vkCreateCommandPool(g_dev, &cmd_pci, NULL, &g_cpool) != VK_SUCCESS) return 0;

    VkCommandBufferAllocateInfo cbai = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = g_cpool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = 1
    };
    if (pfn_vkAllocateCommandBuffers(g_dev, &cbai, &g_cbuf) != VK_SUCCESS) return 0;
    return 1;
}

int gpu_prepare(const uint8_t *spv_code, size_t spv_size) {
    if (g_ready) return 1;
    if (!gpu_init(spv_code, spv_size)) return 0;
    if (!setup_pipeline_and_cmd()) return 0;
    g_ready = 1;
    return 1;
}

uint32_t gpu_mine_batch(const uint32_t ms[8], uint32_t t0, uint32_t t1, uint32_t t2, uint32_t start_nonce, uint32_t groups, uint32_t thresh_w7, uint32_t *found_nonce) {
    if (!g_ready) return 0;
    GpuParams *p = (GpuParams *)g_param_ptr;
    GpuResult *r = (GpuResult *)g_res_ptr;
    for (int i = 0; i < 4; i++) {
        p->ms0[i] = ms[i];
        p->ms1[i] = ms[i + 4];
    }
    p->t0 = t0;
    p->t1 = t1;
    p->t2 = t2;
    p->start_nonce = start_nonce;
    p->thresh_w7 = thresh_w7;
    memcpy(p->K, SHA256_K, sizeof(SHA256_K));
    r->found_flag = 0;
    r->found_nonce = 0;

    VkCommandBufferBeginInfo bi = { .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT };
    pfn_vkBeginCommandBuffer(g_cbuf, &bi);
    pfn_vkCmdBindPipeline(g_cbuf, VK_PIPELINE_BIND_POINT_COMPUTE, g_pipe);
    pfn_vkCmdBindDescriptorSets(g_cbuf, VK_PIPELINE_BIND_POINT_COMPUTE, g_pl, 0, 1, &g_dset, 0, NULL);
    pfn_vkCmdDispatch(g_cbuf, groups, 1, 1);
    pfn_vkEndCommandBuffer(g_cbuf);

    VkSubmitInfo si = { .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &g_cbuf };
    if (pfn_vkQueueSubmit(g_queue, 1, &si, VK_NULL_HANDLE) != VK_SUCCESS) return 0;
    pfn_vkQueueWaitIdle(g_queue);

    if (r->found_flag) {
        *found_nonce = r->found_nonce;
        return 1;
    }
    return 0;
}
